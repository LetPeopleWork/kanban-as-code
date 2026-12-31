"""Read, write and check Kanban as Code files. Used by check-cards.py and backfill-from-ado.py."""

import datetime
import json
import re
from pathlib import Path

import yaml

KEY_LINE = re.compile(r"^([A-Za-z_][\w-]*):", re.M)


class TextLoader(yaml.SafeLoader):
    """Every value stays text (no dates, no yes/no), and a repeated key is an error."""


TextLoader.yaml_implicit_resolvers = {}


def _mapping(loader, node):
    out = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in out:
            raise yaml.constructor.ConstructorError(None, None, f"'{key}' is there twice", key_node.start_mark)
        out[key] = loader.construct_object(value_node, deep=True)
    return out


TextLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def read_yaml(text):
    return yaml.load(text, TextLoader)


def split(text):
    """Return (frontmatter text, body), or (None, text) without a frontmatter."""
    m = re.match(r"---\n(.*?\n)---(?:\n|$)", text, re.S)
    return (m.group(1), text[m.end():]) if m else (None, text)


def blocks(frontmatter):
    """Split a frontmatter into {field: its exact text}, so unknown fields can be kept byte by byte."""
    starts = [(m.group(1), m.start()) for m in KEY_LINE.finditer(frontmatter)]
    ends = [s for _, s in starts[1:]] + [len(frontmatter)]
    return {name: frontmatter[start:end] for (name, start), end in zip(starts, ends)}


def scalar(value):
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9](?:[\w ./:+@-]*\w)?", text) and ": " not in text:
        return text
    return json.dumps(text, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x85", "\\u0085")


class Workflow:
    def __init__(self, path):
        self.path = Path(path)
        self.problems = []
        self.key, self.states = None, {}
        front, body = split(self.path.read_text(encoding="utf-8"))
        try:
            data = read_yaml(front) if front else None
        except yaml.YAMLError as e:
            data, front = None, None
            self.problems.append(("error", f"unreadable YAML: {one_line(e)}"))
        if not isinstance(data, dict):
            if not self.problems:
                self.problems.append(("error", "no frontmatter"))
            data = {}
        elif not (data.get("key") and isinstance(data.get("states"), list) and data["states"]):
            self.problems.append(("error", "`key` or `states` is missing"))
        self.key = data.get("key")
        for s in data.get("states") or []:
            if not isinstance(s, dict) or not s.get("id"):
                self.problems.append(("error", f"a state without `id`: {s}"))
                continue
            if s.get("category") not in ("todo", "doing", "done"):
                self.problems.append(("error", f"state `{s['id']}` needs the category todo, doing or done"))
            self.states[s["id"]] = s.get("category")
        if data and not body.strip():
            self.problems.append(("error", "the body must say how WIP is controlled and what the policies are"))
        if data and not data.get("sle"):
            self.problems.append(("warning", "no `sle`"))
        for limit in data.get("wip") or []:
            unknown = [s for s in limit.get("states", []) if s not in self.states]
            if unknown:
                self.problems.append(("error", f"a `wip` limit names unknown states: {', '.join(unknown)}"))
            if "min" in limit and "max" in limit and int(limit["min"]) > int(limit["max"]):
                self.problems.append(("error", "a `wip` limit has `min` above `max`"))
        self.folders = [self.path.parent / p for src in (data.get("sources") or [{}]) for p in src.get("paths", ["cards/"])]


def one_line(error):
    return " ".join(str(error).split())


def parse_time(text):
    try:
        t = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else None


def card_problems(text, workflow):
    """Return (card fields, [(level, problem)])."""
    front, _ = split(text)
    if front is None:
        return {}, [("error", "no frontmatter")]
    try:
        card = read_yaml(front)
    except yaml.YAMLError as e:
        return {}, [("error", f"unreadable YAML: {one_line(e)}")]
    if not isinstance(card, dict):
        return {}, [("error", "the frontmatter has no fields")]
    out = [("error", f"`{f}` is missing") for f in ("id", "title", "status", "transitions") if not card.get(f)]
    if card.get("id") and not str(card["id"]).startswith(f"{workflow.key}-"):
        out.append(("error", f"the id does not start with {workflow.key}-"))
    if card.get("status") and card["status"] not in workflow.states:
        out.append(("error", f"unknown state `{card['status']}`"))
    moves, before = card.get("transitions") or [], None
    if not isinstance(moves, list) or not all(isinstance(m, dict) for m in moves):
        return card, out + [("error", "`transitions` is not a list of moves")]
    for m in moves:
        if m.get("to") not in workflow.states:
            out.append(("error", f"a move to the unknown state `{m.get('to')}`"))
        at = parse_time(m.get("at"))
        if at is None:
            out.append(("error", f"`{m.get('at')}` is not a time with a time zone"))
        elif before and at < before:
            out.append(("error", f"the move at {m['at']} is out of order"))
        before = at or before
    if moves and card.get("status") and moves[-1].get("to") != card["status"]:
        out.append(("error", f"the status is `{card['status']}` but the last move went to `{moves[-1].get('to')}`"))
    return card, out


def check_folder(root):
    """Check every workflow below root. Yield (level, path, problem)."""
    flows = []
    for path in sorted(Path(root).rglob("workflow.md")):
        if not any(part.startswith(".") for part in path.relative_to(root).parts):
            flows.append(Workflow(path))
    if not flows:
        yield "error", Path(root), "no workflow.md found"
    keys, cards = {}, {}
    for flow in flows:
        for level, problem in flow.problems:
            yield level, flow.path, problem
        if flow.key in keys:
            yield "error", flow.path, f"the key {flow.key} is also used by {keys[flow.key]}"
        keys[flow.key] = flow.path
        for path in sorted(p for f in flow.folders if f.is_dir() for p in f.glob("*.md")):
            card, problems = card_problems(path.read_text(encoding="utf-8"), flow)
            for level, problem in problems:
                yield level, path, problem
            if not card.get("id"):
                continue
            if card["id"] in cards:
                yield "error", path, f"{card['id']} is also the id of {cards[card['id']][0]}"
            elif path.stem != card["id"] and not path.stem.startswith(f"{card['id']}-"):
                yield "warning", path, f"the file name does not start with {card['id']}"
            cards[card["id"]] = (path, card)
    for path, card in cards.values():
        links = card.get("dependencies") or []
        for link in ([card["parent"]] if card.get("parent") else []) + (links if isinstance(links, list) else [links]):
            if link not in cards:
                yield "warning", path, f"refers to {link}, which is not here"
