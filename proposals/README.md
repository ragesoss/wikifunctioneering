# Proposal examples

`examples/` holds worked templates for edit proposals. Your own proposals do
not go here: they live in your workspace, a separate repository that the
harness never tracks (`python3 scripts/workspace.py init` makes it).

The process, the file format and every op: `docs/wikidata-edit-proposals.md`.

```
draft  →  show it (wd_apply.py)  →  the person reads it and says yes
       →  post it with its review code  →  read it back (wd_followup.py)
```

All of these represent real edits that landed on Wikidata:

- `example-new-concept-item.json` — the simplest shape. One `create_item` op.
  Posted as Q139480165 "user interface command."
- `example-concept-with-new-lexeme-sense.json` — three chained ops:
  `create_item` + `add_sense` + `add_claim` with placeholder resolution.
  Posted as Q139480774 "cancel" + a new L13009-S4 sense linked via P5137.
  Its shape is useful; its gloss and P5137 link on a verb sense are the
  mistake `docs/wikidata-edit-proposals.md` warns about ("Verb senses vs.
  noun senses").
- `example-investigate-only.json` — a backlog proposal with no ops, just
  `entities_of_interest` + `open_questions`. Useful when you spot a problem
  on Wikidata that warrants investigation before any edit is possible.
