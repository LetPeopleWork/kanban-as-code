---
name: break-down-work
description: Break a large card on a Kanban as Code board down into smaller cards on the level below, using that level's definition of value. Use when someone asks to split, slice or break down an epic, a feature or any card that is the parent of others, or asks whether an item is too big.
---

# Break work down

This skill proposes the cards below a larger one. **It creates nothing before the person says yes.** How cards are written, checked and pushed is in
the skill [`kanban-as-code`](../kanban-as-code/SKILL.md).

## 1. Read

- The card to break down, its `parent`, and everything that names it as `parent`. What exists already is part of the answer.
- **Earlier decisions.** Search the documents the card links to, and the repository the work is about, for the ID and the title of the card.
  What was decided or ruled out there counts. Where the card and a decision disagree, say so in the proposal.
- The workflow file of its own level, and that of the level **below**, which is where the new cards go. If it is not clear which one that is, ask.
- The **definition of value** of the level below: what makes an item there worth finishing on its own. Teams write it in the text of the workflow file.
  It is not part of the standard yet, so it may be missing. Then ask: "What can somebody see or use when one of these is done?" Offer
  to write the answer into the workflow file. If nobody can answer now, propose with an assumption and name it at the top of the list.

## 2. Split

Look for the smallest item that fits the definition of value and teaches the most. That one comes first. Then ask what makes it better for somebody, one
step at a time. Ways to cut:

- by user or situation: first the most common case, the special ones later
- by step: the shortest way from start to end, then the steps in between
- by rule or data: one rule first, one source first
- by quality: works by hand or for a few, then automatic or for many

Each item has to pass all of these:

| Question | If not |
| --- | --- |
| Does it fit the definition of value? | It is a task and not an item. Put it into the item that needs it. |
| Can it be finished without the ones that come later? | Cut differently, or change the order. |
| Can somebody tell that it is done? | Say what they will see. |
| Is it about as large as the other items on that level? | Cards hold no size. Compare how much the finished ones describe, and how long they took. Split it, or join it with another one. |

A layer ("database", "interface", "tests") is almost never an item. A definition of value is a guideline: if an item breaks it for a good reason, say the reason.

## 3. Propose

Show the list and wait. Keep it short:

```
EP-4 Pay by invoice, 4 items

1. A business customer can choose "invoice" at the checkout, and we send it by hand
   Done when: an order with the payment type "invoice" arrives
2. ...

Left out: reminders for late payments. Nobody asked for them yet.
Not sure: does item 3 also cover refunds?
```

- Say what you left out, and what you are not sure about.
- Name dependencies only where one really has to wait for the other.
- If the card is small enough already, say so and propose nothing.
- If items exist, show only what is missing, and say which ones no longer fit. Do not change them.

## 4. Create

After the yes, create only what was agreed, in the first `todo` state of the level below, each with `parent` set to the ID of the larger card. `order` follows the
agreed order, if that board uses it. Put the "done when" sentence into the text of the card.

One commit for all of them is fine; name the ID of the larger card in the message. Do not move the larger card.
