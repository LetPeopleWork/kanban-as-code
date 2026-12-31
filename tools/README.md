# Tools

Small helpers that connect tools to the files. They are not part of the standard.

| Tool | What it does |
| --- | --- |
| [`backfill-from-git.py`](backfill-from-git.py) | Rebuilds missing `transitions` for cards from their git history. Times are commit times. Cards that already have `transitions` are left alone. |
| [`backfill-from-ado.py`](backfill-from-ado.py) | Turns the items of any Azure DevOps project into cards with their history, comments and attachments, and keeps them in line with every further run. [`mapping.example.yaml`](mapping.example.yaml) shows how to name your project, workflow files and columns. The skill [`backfill-from-ado`](../skills/backfill-from-ado/SKILL.md) walks an agent through it. |
| [`check-cards.py`](check-cards.py) | Says what is wrong with the cards and workflow files in a folder. Exit code 1 for an error, so it can run in CI. |

`backfill-from-ado.py` and `check-cards.py` are a proof of concept and will change. They need [uv](https://docs.astral.sh/uv/),
which fetches the libraries they use. `uv run --script tools/smoke-test.py` tries the backfill with made-up items.
