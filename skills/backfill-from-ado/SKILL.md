---
name: backfill-from-ado
description: Turn the work items of an Azure DevOps project into Kanban as Code cards, with their history, comments and attachments, and bring the cards up to date again later. Use when someone wants to move from Azure DevOps to markdown cards, set up or change the mapping, re-run the backfill, or understand why a run stopped.
---

# Backfill from Azure DevOps

The work is done by a script. Do not write or edit cards yourself to copy an item; change the mapping and run it again.

| File, in the `kanban-as-code` repo | Job |
| --- | --- |
| `tools/backfill-from-ado.py` | reads Azure DevOps and writes the cards, in one commit |
| `tools/mapping.example.yaml` | a mapping to start from, with a comment for each setting |
| `tools/check-cards.py` | checks cards and workflow files |

This skill may be installed away from that repo. If the scripts are not at `../../tools/` from this file, ask where the
clone is, or clone `https://github.com/LetPeopleWork/kanban-as-code`. Below, `$KAC` is that clone.

## What it promises

- Azure DevOps wins for the fields it supplies: title, text, state and history, type, parent, dependencies, assignee, labels,
  order, blocked, url, and those named under `fields` in the mapping.
- Any other field a person added to a card stays, and so does all text below a line `<!-- keep -->`.
- A card made by a person, so without the `url` of an item, is never touched.
- A card is deleted only if its item is in one of the `ignore_states`, for example Removed.
- If anything is unclear or incomplete it stops and writes nothing. It never pushes, and it never writes to Azure DevOps.

## Before the first run

1. **Check the tools.** `uv --version`, `az --version`, and `az extension show --name azure-devops`. The person signs in
   themselves, with `az login` or `az devops login`. Never ask for a token.
2. **Check where the cards go.** A git repository with at least one commit. Items often name customers, so ask whether it is private.
   Check `git rev-parse --show-object-format` too. Many git tools and CI steps cannot read the newer `sha256` format yet, and a
   repository cannot be converted later, so `sha1` is the safe choice.
3. **Agree on the levels.** Usually one workflow file per level, for example `features/workflow.md` and `epics/workflow.md`, each with
   its own `key`. Write them with the person: states, WIP, policies and SLE are their decisions. The format is in `$KAC/SPEC.md`.
4. **Write `mapping.yaml`** next to the workflow folders, starting from the example. To see the types, columns and states in use:

   ```sh
   az boards query --organization URL --wiql "SELECT [System.WorkItemType], [System.State], [System.BoardColumn] FROM WorkItems WHERE [System.TeamProject] = 'NAME' ORDER BY [System.ChangedDate] DESC" -o json
   ```

   It shows at most 1,000 items and only today's columns. That is enough to start: the run names every older column it does not know.
5. Commit the mapping and the workflow files.

## Run it

```sh
uv run --script $KAC/tools/backfill-from-ado.py --mapping mapping.yaml --dry-run --save-read /tmp/ado-read.json
uv run --script $KAC/tools/backfill-from-ado.py --mapping mapping.yaml --from-read /tmp/ado-read.json
uv run --script $KAC/tools/check-cards.py .
```

- Reading takes about a minute for 30,000 changes. While you work on the mapping, repeat the dry run with `--from-read`, which
  takes seconds. The saved read holds the content of all items: keep it out of git and delete it afterwards.
- For a later run, leave out `--save-read` and `--from-read`, so that it reads what is new.
- `--item 123` takes one item, its parents and everything below it, and deletes nothing. It is a good first try.
- Show the person the report before the first real run, and again before they push.

## When it stops

| It says | Do |
| --- | --- |
| the mapping does not know a column or state | Old names are often renames. Ask which state it means today, and add it there. Do not guess. |
| uncommitted changes in the card folders | Show them. The person commits or stashes them. |
| more cards would be deleted than allowed | Find out why first. Add `--allow-deletes N` only after the person agrees. |
| a card was made by a person and has the id of an item | Ask which one keeps the number, and rename the hand-made card. |
| Azure DevOps did not answer | The person signs in again, or checks their rights in the project. |
| cards would be invalid | Read the named problem. It is in the mapping or the workflow file, not in the card. |

If the report says that leftovers of a stopped run were set aside, they are in `git stash list`. Show them before anyone drops them.

**Files above 5 MB** are listed in the report of the run that downloads them. They stay in the git history for good, so decide before
pushing: put the id, which is the first part of the file name, under `keep_in_ado`, undo the commit, and run again.

## When the cards take over

Set `source_of_truth: cards` in the mapping. From then on the script refuses to run, so it cannot overwrite the new work.
