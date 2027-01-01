---
id: KAC-6
title: Backfill transitions from git history
status: done
transitions:
  - { to: next, at: 2026-11-07T15:13:29+01:00, by: benjamin }
  - { to: doing, at: 2026-11-25T16:46:01+01:00, by: benjamin }
  - { to: review, at: 2026-11-25T16:46:01+01:00, by: benjamin }
  - { to: done, at: 2027-01-01T07:26:34Z, by: claude }
---

Since the history moved into the card files, a git reader is no longer part of the standard. It became a repair tool: `tools/backfill-from-git.py` rebuilds missing `transitions` from the git history of a card. We used it for this repo's own cards and for the obAIa cards.

2027-01-01: closed by decision of the maintainer. No second read by the other founder is recorded.
