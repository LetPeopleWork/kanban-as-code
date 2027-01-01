---
name: kanban-as-code
description: Work with a Kanban board that is kept as markdown files in git, following the Kanban as Code standard. Read the board, create a card, move a card to another state, pull the next card, repair a card that the checker refuses, or set up a new board. Use when a repository has a `workflow.md` with `key` and `states` in its header, when someone names a card such as PAY-42, or when they ask what is in progress or what to work on next.
---

# Kanban as Code

A board is a **workflow file** (`workflow.md`: the states, the policies) and its **cards**, one markdown file per item. A card
holds its state and every move that led there. The standard is [SPEC.md](https://github.com/LetPeopleWork/kanban-as-code/blob/main/SPEC.md).
This file is enough for daily work.

## Before you change anything

1. **Find the board.** Look for files named `workflow.md` whose header has `key` and `states`. There can be several, for example one per
   level; a card belongs to the one whose `key` its ID starts with. Ask if it is not clear which one is meant.
2. **Read the whole workflow file**, the text below the header too. It says when a card may enter a state and how much may be in progress.
3. **Find the cards.** They are in `cards/` next to the workflow file, unless `sources` names another repository, branch or folder.
   Only that place counts. A card changed on any other branch is not moved.
4. **Look who owns the cards.** If the README or the workflow file says that another system is the source of truth, create and move the
   item there, and bring the cards up to date the way the README describes. A change made only here would be overwritten.
5. **Get the newest version:** `git pull --rebase` on the branch that holds the cards. If there are changes you did not make, leave them alone
   and tell the person.

## Move a card

A move is **two edits in one file**, and nothing else:

```diff
-status: ready
+status: build
 transitions:
   - { to: ready, at: 2026-11-02T09:00:00Z }
+  - { to: build, at: 2026-11-04T13:30:00Z, by: alice }
```

- Use the `id` of the state, not its `name`. A state marked `retired` is not a target.
- Take the time from the clock, never from your head: `date -u +%Y-%m-%dT%H:%M:%SZ`. It must not be earlier than the last entry.
- `by` is whoever moved the card. An agent uses its own name, for example `claude`.
- Add exactly one entry, for the state the card enters now. Do not fill in states it skipped.
- Never change or remove an older entry. Leave every other line as it is, also fields you do not know and the way the file is formatted.
- If the card already is in that state, there is nothing to do.

Before the move, compare with the policies and the WIP rule of the workflow file. A policy can say what must be true before a card enters a state, or what
happens while it is there. If the text leaves that open, ask. If the card does not meet them, or the limit would be
broken, say so and ask. Do not decide it yourself, and do not move another card to make room.

Then [check, commit and push](#check-commit-push).

## Pull the next card

Pulling is a move to the first `doing` state. Candidates are cards in the last `todo` state. Leave out cards with `blocked: true` and cards whose
`dependencies` are not done. Lower `order` comes first. Name your choice and the reason before you move it, unless you were told to just take the next one.

## Create a card

1. **Is it there already?** Search the titles first.
2. **The ID** is the `key`, a hyphen and something unique. If the others are numbered, take the highest number in use plus one. Look at the
   IDs inside the files, not only at the file names.
3. **The file** begins with the ID and a hyphen. What follows is a short form of the title: `PAY-43-export-the-report.md`.

```markdown
---
id: PAY-43
title: Export the report
status: ready
transitions:
  - { to: ready, at: 2026-11-04T13:30:00Z, by: alice }
---

What we want and why.
```

The first entry is the creation. A new card starts in the first `todo` state, unless somebody says otherwise. Put a title with `: ` or ` #` in it in quotes.

Add these only if you know them: `type`, `labels`, `assignee`, `parent` and `dependencies` (IDs of cards), `order`, `blocked: true`, `url`.

## Check, commit, push

**Check** with the tool of the standard, if it is there. It needs [uv](https://docs.astral.sh/uv/):

```sh
uv run --script PATH/TO/kanban-as-code/tools/check-cards.py FOLDER
```

Without it, check by hand: `status` is the `to` of the last entry; every `to` is the `id` of a state; the times are in order and have `Z` or an offset;
the ID begins with the key and no other card has it.

**Commit** this one card, with its ID in the message, and leave the hooks on:

```sh
git add cards/PAY-42-export-the-report.md
git commit -m "PAY-42: move to build"
git push
```

Push at once. Until then nobody else sees the move.

**If the push is refused,** somebody was faster. Run `git pull --rebase`:

| What happens | Do |
| --- | --- |
| No conflict | Check again, because a new card can now have an ID that somebody else took too. If so, give **your** card the next free number: in the ID, the file name and the commit message (`git commit --amend`). Then push. |
| Conflict in your card | `git rebase --skip` drops your move and keeps theirs. Read the card again. Already in the state you wanted: done. Anything else: tell the person who moved it and where, and do not move it back. If you wanted to pull it, pick another card. |

After three refused pushes, stop and say so. Never force a push.

## Repair a card

The checker says which card is wrong and why. Fix what has only one answer, and ask about the rest:

| Problem | Do |
| --- | --- |
| `status` and the last entry differ | `git log -p -- FILE` shows who changed what. If the move is clear from it, add the missing entry with the time of that commit. |
| `transitions` is missing or has a gap | Do not invent entries. `tools/backfill-from-git.py` of the standard rebuilds a missing list from git. Show what it added. |
| An ID is there twice | The newer card gets the next free number. Then correct `parent` and `dependencies` that meant it. |
| An unknown state | If the workflow file renamed it, the old `id` should have stayed. Ask. |

## Set up a board

States, WIP, policies and the service level expectation are the team's decisions. Ask for them one at a time, with a suggestion, and write down what they say.

```markdown
---
key: PAY
states:
  - { id: ready, name: Ready, category: todo }
  - { id: build, name: Build, category: doing }
  - { id: live, name: Live, category: done }
sle: { days: 8, probability: 85 }
---

## How we control WIP
At most two items per person in Build.

## Policies
- Ready: the card says what we want and why.
- Build: someone works on it.
- Live: it is in production.
```

- `category` is `todo`, `doing` or `done`. An item is started when it first enters a `doing` state.
- `sle`, the WIP rule and the policies are required.
- Put the cards where everybody pushes directly. If the team works on feature branches, use a branch only for the board; section 5 of the standard shows how.
- To rename a state later, change its `name` and never its `id`. A state that is no longer used gets `retired: true`; do not delete it.

## Not covered by the standard

There is no rule yet for work that will not be done. Ask what the team does, and do not delete a card on your own.
