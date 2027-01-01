#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3", "markdownify==1.2.0"]
# ///
"""Bring Kanban as Code cards in line with an Azure DevOps project. Run it as often as you like.

Usage:
    tools/backfill-from-ado.py --mapping PATH/mapping.yaml [--item NUMBER] [--dry-run]

The mapping (see mapping.example.yaml) names the project, the workflow files and which column is which state.
You need the Azure CLI with the azure-devops extension, signed in.

- Azure DevOps wins for the fields it supplies. Fields you add to a card stay, and so does all text below a
  line `<!-- keep -->`. Cards without the `url` of an ADO item are yours and are never touched.
- Nothing is written until everything is read and every card is valid. Then there is one commit, or none if
  nothing changed. It never pushes.
- A card is deleted only if its item is in one of the `ignore_states`.
"""

import argparse
import collections
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from urllib.parse import quote, unquote

from markdownify import markdownify

from kanban_cards import Workflow, blocks, card_problems, read_yaml, scalar, split

KEEP = "<!-- keep -->"
SECONDS, TRIES = 120, 3
ATTACHMENT = re.compile(
    r"(?:https?://[^\s\"'()<>]*?_apis/wit/attachments|\x06)/([0-9a-fA-F-]{36})(?:\?fileName=([^\s\"'()<>&]*))?[^\s\"'()<>]*", re.I)
OUR_FILE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}-")
OWN = ["id", "title", "type", "status", "transitions", "parent", "dependencies", "assignee", "labels", "order", "blocked"]


def stop(message):
    sys.exit(f"STOPPED, nothing written: {message}")


# --- Reading Azure DevOps -------------------------------------------------------------------------------------

class Ado:
    def __init__(self, organization, project):
        self.organization, self.project = organization.rstrip("/"), project

    def call(self, resource, query=(), route=(), body=None, version="7.1", out_file=None):
        cmd = ["az", "devops", "invoke", "--organization", self.organization, "--area", "wit", "--resource", resource,
               "--api-version", version, "-o", "json", "--route-parameters", f"project={self.project}", *route]
        if query:
            cmd += ["--query-parameters", *query]
        if out_file:
            cmd += ["--accept-media-type", "application/octet-stream", "--out-file", str(out_file)]
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            if body is not None:
                json.dump(body, f)
                f.flush()
                cmd += ["--http-method", "POST", "--in-file", f.name]
            done = self.run(cmd, resource)
        if done.returncode:
            stop(f"Azure DevOps did not answer ({resource}). If you are not signed in, run `az login` "
                 f"or `az devops login`.\n{done.stderr.strip()[:600]}")
        return None if out_file else json.loads(done.stdout)

    def run(self, cmd, resource):
        """Every call only reads, so one that hangs can be asked again."""
        for _ in range(TRIES):
            try:
                return subprocess.run(cmd, capture_output=True, text=True, timeout=SECONDS)
            except subprocess.TimeoutExpired:
                print(f"No answer for {SECONDS} seconds ({resource}), asking again ...", file=sys.stderr)
        stop(f"Azure DevOps did not answer {TRIES} times in a row ({resource}). Try again later.")

    def pages(self, resource, query=(), version="7.1"):
        """Follow the pages to the last one. A page that is not marked as last must lead on."""
        out, token = [], None
        while True:
            page = self.call(resource, [*query, *([f"continuationToken={token}"] if token else [])], version=version)
            out += page["values"]
            if page["isLastBatch"]:
                return out
            if not page.get("continuationToken") or page["continuationToken"] == token:
                stop(f"the pages of {resource} ended before the last one")
            token = page["continuationToken"]

    def items(self, ids):
        body = {"ids": ids, "$expand": "all", "errorPolicy": "Omit"}
        return [i for i in self.call("workItemsBatch", body=body)["value"] if i]

    def comments(self, number):
        out, token = [], None
        while True:
            page = self.call("comments", [f"continuationToken={token}"] if token else [], [f"workItemId={number}"],
                             version="7.1-preview")
            out += page["comments"]
            token = page.get("continuationToken") or page.get("continuation_token")
            if not token:
                return sorted(({"at": c["createdDate"], "by": person_text(c["createdBy"]), "text": c["text"],
                                "format": c.get("format", "html")} for c in out), key=lambda c: c["at"])


def person_text(value):
    return f"{value['displayName']} <{value.get('uniqueName', '')}>" if isinstance(value, dict) else value or ""


def read_all(ado, wanted_types, ignored):
    """Return (items by number, history by number, comments by number, numbers ADO no longer hands out)."""
    with ThreadPoolExecutor(6) as pool:
        fields = "fields=System.WorkItemType,System.State,System.BoardColumn,System.ChangedDate,System.ChangedBy"
        revisions = pool.submit(ado.pages, "workItemRevisions", [fields])
        talk = pool.submit(ado.pages, "workItemRevisionsDiscussions", version="7.1-preview")
        history = collections.defaultdict(dict)
        for r in revisions.result():
            history[r["id"]][r["rev"]] = r["fields"]
        history = {n: [f for _, f in sorted(revs.items())] for n, revs in history.items()}
        ids = sorted(n for n, revs in history.items()
                     if revs[-1]["System.WorkItemType"] in wanted_types and revs[-1]["System.State"] not in ignored)
        parts = [ids[i:i + 200] for i in range(0, len(ids), 200)]
        items = {i["id"]: i for part in pool.map(ado.items, parts) for i in part}

        texts = collections.defaultdict(dict)
        by_rev = {(r["id"], r["rev"]): r["fields"] for r in revisions.result()}
        for r in talk.result():
            c = r["commentVersionRef"]
            made = by_rev.get((r["id"], c["createdInRevision"]))
            old = texts[r["id"]].get(c["commentId"])
            if made and (old is None or c["version"] > old["version"]):
                texts[r["id"]][c["commentId"]] = {
                    "at": made["System.ChangedDate"], "by": made["System.ChangedBy"], "text": c.get("text"),
                    "version": c["version"], "format": "html" if re.search(r"<\w+[^>]*>", c.get("text") or "") else "markdown"}
        # The fast bulk read does not say which comments were deleted. Where the number differs, ask for that item.
        comments, ask = {}, []
        for n, item in items.items():
            known = sorted(texts.get(n, {}).values(), key=lambda c: c["at"])
            if len(known) == item["fields"].get("System.CommentCount", 0) and all(c["text"] for c in known):
                comments[n] = known
            else:
                ask.append(n)
        comments.update(zip(ask, pool.map(ado.comments, ask)))
    return items, history, comments, [n for n in ids if n not in items]


# --- From an ADO item to a card -------------------------------------------------------------------------------

class Plan:
    def __init__(self, config, base):
        self.base, self.report = base, collections.defaultdict(list)
        self.people = {k.lower(): v for k, v in (config.get("people") or {}).items()}
        self.blocked_tag = config.get("blocked_tag")
        self.extra, self.body = config.get("fields") or {}, config.get("body") or {}
        self.organization, self.project = config["organization"].rstrip("/"), config["project"]
        self.stay = {guid.lower() for guid in config.get("keep_in_ado") or []}
        self.levels, self.by_type = [], {}
        for entry in config["levels"]:
            flow = Workflow(base / entry["workflow"])
            errors = [p for level, p in flow.problems if level == "error"]
            if errors:
                stop(f"{flow.path}: {errors[0]}")
            level = {"flow": flow, "types": entry["types"], "folder": flow.folders[0], "columns": {}, "states": {}}
            for kind in ("columns", "states"):
                for state, names in (entry.get(kind) or {}).items():
                    if state not in flow.states:
                        stop(f"the mapping names the state `{state}`, which {flow.path} does not have")
                    level[kind].update({name: state for name in names})
            self.levels.append(level)
            self.by_type.update({t: level for t in entry["types"]})
        self.unknown = collections.Counter()

    def url(self, number):
        return f"{self.organization}/{quote(self.project)}/_workitems/edit/{number}"

    def remote(self, guid):
        return f"{self.organization}/{quote(self.project)}/_apis/wit/attachments/{guid}"

    def short(self, text):
        name, _, email = person_text(text).partition(" <")
        found = self.people.get(email.rstrip(">").lower()) or self.people.get(name.lower())
        if not found:
            self.report["People without a short name"].append(name)
        return found or name

    def moves(self, number, revisions, level, ignored):
        out = []
        for f in revisions:
            if f["System.State"] in ignored:
                continue
            column = f.get("System.BoardColumn")
            state = level["columns"].get(column) if column else level["states"].get(f["System.State"])
            if state is None:
                kind, name = ("column", column) if column else ("state", f["System.State"])
                self.unknown[f"{kind} `{name}` ({level['flow'].key}, for example item {number})"] += 1
                continue
            if out and out[-1][0] == state:
                continue
            at = f["System.ChangedDate"][:19] + "Z"
            if out and at < out[-1][1]:
                self.report["Moves whose time was before the move they follow, set to that time"].append(f"{number}: {at}")
                at = out[-1][1]
            out.append((state, at, self.short(f["System.ChangedBy"])))
        return out

    def text(self, value, is_markdown, card_id, files):
        def local(m):
            if m.group(1).lower() in self.stay:
                return self.remote(m.group(1).lower())
            name = f"{m.group(1).lower()}-{safe_name(m.group(2) or 'file')}"
            files[m.group(1).lower()] = name
            return f"../attachments/{card_id}/{name}"
        value = ATTACHMENT.sub(local, unescape(value) if is_markdown else value)
        if not is_markdown:
            value = markdownify(value, heading_style="ATX", bullets="-")
        lines = [line.rstrip() for line in value.replace("\r", "").replace("\u00a0", " ").split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        return text.replace(KEEP, "")

    def card(self, item, moves, comments, ids):
        """Return (id, frontmatter lines, body, {attachment id: file name})."""
        f, number, files = item["fields"], item["id"], {}
        card_id, formats = ids[number], item.get("multilineFieldsFormat") or {}
        links = collections.defaultdict(list)
        for r in item.get("relations") or []:
            links[r["rel"]].append(r)
        tags = [t.strip() for t in (f.get("System.Tags") or "").split(";") if t.strip()]
        parent = f.get("System.Parent")
        if parent and parent not in ids:
            self.report["Parent has no card, so the card has no parent"].append(f"{card_id} (parent {parent})")
        before = sorted(int(r["url"].rsplit("/", 1)[1]) for r in links["System.LinkTypes.Dependency-Reverse"])
        self.report["Predecessors without a card, left out"] += [f"{card_id} ({n})" for n in before if n not in ids]
        rank = f.get("Microsoft.VSTS.Common.StackRank")
        type_name = self.by_type[f["System.WorkItemType"]]["types"][f["System.WorkItemType"]]

        def listed(values):
            return "[" + ", ".join(scalar(v) if "," not in v else json.dumps(v, ensure_ascii=False) for v in values) + "]"
        front = [("id", card_id), ("title", scalar(" ".join(f["System.Title"].split()))), ("type", scalar(type_name) if type_name else None),
                 ("status", moves[-1][0]),
                 ("transitions", "".join(f"\n  - {{ to: {s}, at: {at}, by: {json.dumps(by, ensure_ascii=False) if ',' in by else scalar(by)} }}"
                                         for s, at, by in moves)),
                 ("parent", ids.get(parent)),
                 ("dependencies", listed(ids[n] for n in before if n in ids) if any(n in ids for n in before) else None),
                 ("assignee", scalar(self.short(f["System.AssignedTo"])) if f.get("System.AssignedTo") else None),
                 ("labels", listed(t for t in tags if t != self.blocked_tag) if set(tags) - {self.blocked_tag} else None),
                 ("order", f"{rank:.15g}" if rank is not None else None),
                 ("blocked", "true" if self.blocked_tag in tags else None)]
        for name, field in self.extra.items():
            value = f.get(field)
            plain = " ".join(markdownify(str(value)).split()) if value not in (None, "") else ""
            front.append((name, scalar(plain) if plain else None))
        front.append(("url", self.url(number)))
        lines = {k: f"{k}:{v if k == 'transitions' else ' ' + v}\n" for k, v in front if v}

        parts = []
        for heading, field in [(None, "System.Description"), *self.body.items()]:
            if f.get(field):
                text = self.text(f[field], formats.get(field) == "markdown", card_id, files)
                if text:
                    parts.append(f"## {heading}\n\n{text}" if heading else text)
        attached = []
        for r in links["AttachedFile"]:
            guid, name = r["url"].rsplit("/", 1)[1].lower(), r["attributes"].get("name") or "file"
            if guid in self.stay:
                attached.append(f"- [{name}]({self.remote(guid)}) (still in Azure DevOps)")
                continue
            files[guid] = files.get(guid) or f"{guid}-{safe_name(name)}"
            attached.append(f"- [{name}](../attachments/{card_id}/{files[guid]})")
        if attached:
            parts.append("## Attachments\n\n" + "\n".join(sorted(attached)))
        said = []
        for c in comments:
            text = self.text(c["text"] or "", c["format"] == "markdown", card_id, files)
            said.append(f"### {self.short(c['by'])}, {c['at'][:16].replace('T', ' ')} UTC\n\n{text}".rstrip())
        if said:
            parts.append("## Comments\n\n" + "\n\n".join(said))
        return card_id, lines, "\n\n".join(parts), files


def safe_name(name):
    return re.sub(r"[^\w.-]+", "_", unquote(name)).strip("._") or "file"


# --- Files and git --------------------------------------------------------------------------------------------

def git(base, *args):
    done = subprocess.run(["git", "-C", str(base), *args], capture_output=True, text=True)
    if done.returncode:
        stop(f"git {args[0]}: {done.stderr.strip()}")
    return done.stdout


def merge(lines, body, old_text, own):
    """Put the ADO fields first, then the fields a person added, exactly as they were."""
    kept, tail = "", ""
    if old_text is not None:
        old_front, old_body = split(old_text)
        kept = "".join(text for name, text in blocks(old_front or "").items() if name not in own)
        if KEEP in old_body:
            tail = KEEP + old_body.split(KEEP, 1)[1]
    text = "---\n" + "".join(lines.values()) + kept + "---\n"
    if body:
        text += f"\n{body}\n"
    return text + (f"\n{tail}" if tail else "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mapping", required=True, type=Path)
    ap.add_argument("--item", type=int, help="only this item, its parents and everything below it; deletes nothing")
    ap.add_argument("--dry-run", action="store_true", help="say what would change and write nothing")
    ap.add_argument("--allow-deletes", type=int, default=20, metavar="N", help="stop if more cards would go (default 20)")
    ap.add_argument("--save-read", type=Path, metavar="FILE", help="keep what was read from ADO, for --from-read")
    ap.add_argument("--from-read", type=Path, metavar="FILE", help="use a saved read instead of asking ADO")
    args = ap.parse_args()

    config, base = read_yaml(args.mapping.read_text(encoding="utf-8")), args.mapping.resolve().parent
    if config.get("source_of_truth") != "ado":
        stop("the mapping says that Azure DevOps is no longer the source of truth")
    ignored = set(config.get("ignore_states") or ["Removed"])
    plan = Plan(config, base)
    folders = [f for lv in plan.levels for f in (lv["folder"], lv["folder"].parent / "attachments")]
    paths = [str(f.relative_to(base)) for f in folders]
    marker = Path(git(base, "rev-parse", "--absolute-git-dir").strip()) / "backfill-running"

    def dirty():
        return git(base, "status", "--porcelain", "-uall", "--", *paths).strip()

    def in_use():
        return [p for p, f in zip(paths, folders) if f.exists() or git(base, "ls-files", "--", p)]
    if dirty() and not marker.exists() and not args.dry_run:
        stop(f"there are uncommitted changes in the card folders. Commit or stash them first.\n{dirty()}")

    ado = Ado(config["organization"], config["project"])
    if args.from_read:
        items, history, comments, gone = json.loads(args.from_read.read_text())
        items, history, comments = ({int(k): v for k, v in d.items()} for d in (items, history, comments))
    else:
        print("Reading Azure DevOps, this takes a minute or two ...", file=sys.stderr)
        items, history, comments, gone = read_all(ado, plan.by_type, ignored)
    if args.save_read:
        args.save_read.write_text(json.dumps([items, history, comments, gone]))

    ids = {n: f"{plan.by_type[i['fields']['System.WorkItemType']]['flow'].key}-{n}" for n, i in items.items()}
    chosen = set(items)
    if args.item:
        if args.item not in items:
            stop(f"item {args.item} was not found, or its type or state is left out by the mapping")
        parent_of = {n: i["fields"].get("System.Parent") for n, i in items.items()}
        chosen, grew = {args.item}, True
        while grew:
            more = {n for n, p in parent_of.items() if p in chosen} - chosen
            chosen, grew = chosen | more, bool(more)
        up = parent_of.get(args.item)
        while up in items and up not in chosen:
            chosen.add(up)
            up = parent_of.get(up)

    if marker.exists() and dirty() and not args.dry_run:
        plan.report["Left over from a run that stopped, set aside (see `git stash list`)"] += dirty().splitlines()
        git(base, "stash", "push", "--include-untracked", "-m", "Left over from a backfill that stopped", "--", *in_use())

    # Cards on disk. The ones with the address of an ADO item came from here, all others belong to a person.
    on_disk, theirs, from_url = collections.defaultdict(list), {}, {plan.url(n): n for n in history}
    for level in plan.levels:
        for path in sorted(level["folder"].glob("*.md")):
            text = path.read_text(encoding="utf-8")
            try:
                card = read_yaml(split(text)[0] or "") or {}
            except Exception:
                card = {}
            number = from_url.get(card.get("url"))
            if number is not None and path.stem.endswith(f"-{number}"):
                on_disk[number].append((path, text))
            else:
                theirs[path.stem] = theirs[card.get("id")] = path

    own, writes, deletes, downloads, invalid, unused = {*OWN, "url", *plan.extra}, {}, [], [], [], []
    for number in sorted(chosen):
        level = plan.by_type[items[number]["fields"]["System.WorkItemType"]]
        moves = plan.moves(number, history[number], level, ignored)
        if not moves:
            continue
        card_id, lines, body, files = plan.card(items[number], moves, comments[number], ids)
        if card_id in theirs:
            stop(f"{theirs[card_id]} was made by a person and has the id of ADO item {number}")
        path = level["folder"] / f"{card_id}.md"
        old = next((t for p, t in on_disk[number] if p == path), on_disk[number][0][1] if on_disk[number] else None)
        text = merge(lines, body, old, own)
        invalid += [f"{card_id}: {p}" for lv, p in card_problems(text, level["flow"])[1] if lv == "error"]
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            writes[path] = text
        deletes += [p for p, _ in on_disk[number] if p != path]
        target = level["folder"].parent / "attachments" / card_id
        downloads += [(guid, target / name) for guid, name in files.items() if not (target / name).exists()]
        unused += [f for f in target.glob("*") if OUR_FILE.match(f.name) and f.name not in files.values()]
    if plan.unknown:
        stop("the mapping does not know\n  " + "\n  ".join(plan.unknown))
    if invalid:
        stop("these cards would be invalid\n  " + "\n  ".join(invalid))
    if not args.item:
        for number, cards in on_disk.items():
            if history[number][-1]["System.State"] in ignored:
                deletes += [p for p, _ in cards]
            elif number not in items and cards:
                plan.report["Card kept, but its item is no longer in ADO or its type is left out"].append(cards[0][0].stem)
        left_out = collections.Counter(revs[-1]["System.WorkItemType"] + (" in state " + revs[-1]["System.State"] if revs[-1]["System.State"] in ignored else "")
                                       for n, revs in history.items() if n not in items and n not in gone)
        plan.report["Left out"] += [f"{count} x {name}" for name, count in sorted(left_out.items())]
        if gone:
            plan.report["Left out"].append(f"{len(gone)} x deleted in ADO, or not readable for you")
    if len(deletes) > args.allow_deletes:
        stop(f"{len(deletes)} cards would be deleted. If that is right, add --allow-deletes {len(deletes)}.")
    new = [p for p in writes if not p.exists()]

    # A card whose last commit is not from a backfill was edited by hand, and ADO now wins again.
    if len(new) < len(writes):
        last = {}
        for chunk in git(base, "log", "--format=%x00%s", "--name-only", "-z", "--", *paths).split("\x00\x00") if git(base, "rev-list", "-n1", "--all") else []:
            subject, *names = [s.strip("\n") for s in chunk.strip("\x00").split("\x00")]
            for name in names:
                last.setdefault(name, subject)
        plan.report["Edited by hand, Azure DevOps wins for its own fields"] += [
            p.stem for p in writes if p.exists() and not last.get(str(p.relative_to(base)), "Backfill").startswith("Backfill")]

    if not args.dry_run and (writes or deletes or downloads or unused):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(6) as pool:
            def fetch(job):
                (guid, target), where = job, Path(tmp) / job[0]
                ado.call("attachments", route=[f"id={guid}"], out_file=where)
                return target, where.read_bytes()
            fetched = list(pool.map(fetch, downloads))
        plan.report["Files above 5 MB. To leave one in ADO, name its id under `keep_in_ado` in the mapping"] += [
            f"{path.name}: {len(data) / 1e6:.0f} MB" for path, data in fetched if len(data) > 5e6]
        marker.write_text("A backfill is writing. If none runs, the next one cleans up.\n")
        for path, data in [*fetched, *((p, t.encode()) for p, t in writes.items())]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for path in deletes:
            path.unlink()
            unused += [f for f in (path.parent.parent / "attachments" / path.stem).glob("*") if OUR_FILE.match(f.name)]
        for f in set(unused):
            f.unlink()
        if dirty():
            existing = in_use()
            git(base, "add", "-A", "--", *existing)
            git(base, "commit", "-q", "-m", f"Backfill from Azure DevOps: {len(new)} new, {len(writes) - len(new)} changed, {len(deletes)} deleted",
                "--", *existing)
    if not args.dry_run:
        marker.unlink(missing_ok=True)

    print(f"{'Would write: ' if args.dry_run else ''}{len(new)} new, {len(writes) - len(new)} changed, {len(deletes)} deleted, "
          f"{len(downloads)} file(s) downloaded, {len(chosen) - len(writes)} unchanged")
    for title, entries in plan.report.items():
        if entries:
            unique = list(dict.fromkeys(entries))
            print(f"\n{title} ({len(unique)}):")
            print("\n".join(f"  {e}" for e in unique[:30]) + (f"\n  ... and {len(unique) - 30} more" if len(unique) > 30 else ""))


if __name__ == "__main__":
    main()
