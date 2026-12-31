#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml==6.0.3", "markdownify==1.2.0"]
# ///
"""Try the backfill with made-up items in a throwaway repository: what it writes, and what a re-run must not lose."""

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
FLOW = "---\nkey: {}\nstates:\n  - {{ id: ready, category: todo }}\n  - {{ id: build, category: doing }}\n  - {{ id: live, category: done }}\nsle: {{ days: 8, probability: 85 }}\n---\n\nTwo items per person. Ready: written down.\n"
MAPPING = """source_of_truth: ado
organization: https://dev.azure.com/example
project: Web Shop
levels:
  - workflow: features/workflow.md
    types: { User Story: "", Bug: bug }
    columns: { ready: [New], build: [Doing], live: [Done] }
    states: { ready: [New], build: [Active], live: [Closed] }
  - workflow: epics/workflow.md
    types: { Epic: "" }
    columns: { ready: [New], build: [Doing], live: [Done] }
people: { alice@example.com: alice }
"""


def rev(kind, column, at, state="Active"):
    return {"System.WorkItemType": kind, "System.State": state, "System.BoardColumn": column,
            "System.ChangedDate": at, "System.ChangedBy": "Alice <alice@example.com>"}


def item(number, kind, title, **more):
    return {"id": number, "fields": {"System.WorkItemType": kind, "System.Title": title, "System.CommentCount": 0, **more}}


ITEMS = {1: item(1, "Epic", "Sell: \"more\" #shoes"),
         2: item(2, "User Story", "yes", **{"System.Parent": 1, "System.Description": "<p>Why <b>now</b></p>"}),
         3: item(3, "Bug", "Broken cart", **{"System.Tags": "a; b"})}
HISTORY = {1: [rev("Epic", "New", "2026-01-01T10:00:00.5Z")],
           2: [rev("User Story", "New", "2026-01-02T10:00:00Z"), rev("User Story", "Doing", "2026-01-03T10:00:00Z")],
           3: [rev("Bug", "Doing", "2026-01-05T10:00:00Z"), rev("Bug", "Done", "2026-01-04T10:00:00Z")]}
COMMENTS = {1: [], 2: [{"at": "2026-01-03T11:00:00Z", "by": "Alice <alice@example.com>", "text": "Ask Bob", "format": "markdown"}], 3: []}


def main():
    with tempfile.TemporaryDirectory() as tmp:
        repo, read = Path(tmp) / "cards", Path(tmp) / "read.json"
        for folder, key in (("features", "F"), ("epics", "E")):
            (repo / folder).mkdir(parents=True)
            (repo / folder / "workflow.md").write_text(FLOW.format(key))
        (repo / "mapping.yaml").write_text(MAPPING)
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                                        capture_output=True, text=True, check=True).stdout
        git("init", "-q")
        git("config", "user.name", "t")
        git("config", "user.email", "t@example.com")
        git("config", "commit.gpgsign", "false")
        commit = lambda text: (git("add", "-A"), git("commit", "-q", "-m", text))
        commits = lambda: int(git("rev-list", "--count", "HEAD"))
        commit("set-up")

        def run(items=ITEMS, history=HISTORY, gone=(), *more):
            read.write_text(json.dumps([items, history, COMMENTS, list(gone)]))
            p = subprocess.run([sys.executable, str(HERE / "backfill-from-ado.py"), "--mapping", str(repo / "mapping.yaml"),
                                "--from-read", str(read), *more], capture_output=True, text=True)
            return p.returncode, p.stdout + p.stderr

        def check(name, ok, output=""):
            print(("ok    " if ok else "FAIL  ") + name)
            if not ok:
                sys.exit(output)
        story, bug, epic = (repo / p for p in ("features/cards/F-2.md", "features/cards/F-3.md", "epics/cards/E-1.md"))

        code, out = run()
        text = story.read_text() if story.exists() else ""
        check("cards are written and valid, in one commit", code == 0 and commits() == 2 and "parent: E-1" in text
              and "{ to: build, at: 2026-01-03T10:00:00Z, by: alice }" in text and "Why **now**" in text and "Ask Bob" in text, out + text)
        check("a move back in time gets the time before it", bug.read_text().count("at: 2026-01-05T10:00:00Z") == 2, bug.read_text())
        code, out = run()
        check("a second run changes nothing and makes no commit", code == 0 and commits() == 2 and "0 new, 0 changed" in out, out)

        story.write_text(text.replace("title: yes", "title: Mine").replace("url:", "forecast: 2026-02-01\nurl:") + "\n<!-- keep -->\nmy note\n")
        own = repo / "features/cards/F-900.md"
        own.write_text("---\nid: F-900\ntitle: By hand\nstatus: ready\ntransitions:\n  - { to: ready, at: 2026-01-01T10:00:00Z }\n---\n")
        code, out = run()
        check("it refuses to run over uncommitted work", code != 0 and "uncommitted" in out and "Mine" in story.read_text(), out)
        commit("by hand")
        code, out = run()
        now = story.read_text()
        check("ADO wins its own fields, the rest and hand-made cards stay", code == 0 and "Mine" not in now and "forecast: 2026-02-01" in now
              and now.endswith("<!-- keep -->\nmy note\n") and own.exists() and "Edited by hand" in out, out + now)
        count = commits()
        code, out = run()
        check("and then a second run again changes nothing", code == 0 and commits() == count, out)

        (repo / ".git/backfill-running").write_text("")
        bug.write_text("half a card")
        code, out = run()
        check("leftovers of a stopped run are set aside", code == 0 and "half a card" in git("stash", "show", "-p") and "Broken cart" in bug.read_text(), out)

        items, history = copy.deepcopy(ITEMS), copy.deepcopy(HISTORY)
        items[2]["fields"]["System.WorkItemType"] = "Epic"
        history[2].append(rev("Epic", "Doing", "2026-01-06T10:00:00Z"))
        code, out = run(items, history)
        moved = repo / "epics/cards/E-2.md"
        check("a card that changes its level keeps what a person added", code == 0 and not story.exists() and "my note" in moved.read_text(), out)

        items, history = {1: ITEMS[1]}, copy.deepcopy(HISTORY)
        history[3].append(rev("Bug", None, "2026-01-07T10:00:00Z", "Removed"))
        code, out = run(items, history, [2])
        check("only the card of a Removed item is deleted", code == 0 and not bug.exists() and moved.exists() and own.exists(), out)

        history = {**HISTORY, 900: [rev("Bug", "New", "2026-01-07T10:00:00Z")]}
        COMMENTS[900] = []
        code, out = run({**ITEMS, 900: item(900, "Bug", "Clash")}, history)
        check("a hand-made card with the number of an item stops the run", code != 0 and "made by a person" in out and "By hand" in own.read_text(), out)
        code, out = run(ITEMS, {**HISTORY, 1: [rev("Epic", "Parked", "2026-01-01T10:00:00Z")]})
        check("an unknown column stops the run and is named", code != 0 and "Parked" in out and not git("status", "--porcelain"), out)


main()
