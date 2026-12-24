# Spec examples

One function as the harness's tools take it. Your own specs live in your
workspace's `zobjects/` (`python3 scripts/workspace.py init`).

- `frequency_of_midi_note.func.json` — the function shell (Z33682)
- `frequency_of_midi_note.comp.json` — its composition
- `frequency_of_midi_note_test_1.tester.json` — one of its tests

In a proposal that makes the function, its composition and tests name it by a
placeholder, `{NEW_FN}`, where these have its ZID
(`docs/wikidata-edit-proposals.md`, "create_zobject").

`sentence_segmentation_golden_rules.json` is data: the 52 rules that
`scripts/score_segmentation.py` and `scripts/gen_segmentation_testers.rb` read.
