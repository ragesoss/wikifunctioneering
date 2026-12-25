# Edit proposals: Wikidata and Wikifunctions

When a change to Wikidata comes up in any context — a missing lexeme
sense link, an incorrect P5137 target, a new concept we need to host a
lookup — use this workflow instead of jumping straight to the API.
The workflow gives the reviewer (you) structured context before
posting, and it leaves a paper trail of *why* the edit was made.

## When to reach for this

- You notice a Wikidata item/lexeme/statement that affects our work
  and wants changing (missing, wrong, or could be improved).
- You want to propose a new Q-item or Lexeme sense.
- You want to flag an investigation for later without committing to
  a fix — the proposal format supports "no ops" backlog entries.

If you're just reading Wikidata to understand something, use the
utility scripts directly (`wd_inspect`, `wd_pattern`, `wd_senses`,
`wd_search`) without creating a proposal.

## The data model

A **proposal** is a JSON file at `proposals/<slug>.json` in your
**workspace**, a repository of your own that the harness never tracks
(`scripts/workspace.py`: `init` makes it at `workspace/`, or wherever
`WF_WORKSPACE` says; run bare, it lists every proposal and its state). One
proposal is one item or one function plus whatever it needs, so that one
reading and one yes cover something whole:

```
{
  "slug": "<slug>",                    // matches the filename
  "kind": "<shape>",                   // free-form; e.g. new_concept_item, investigate
  "status": "draft" | "posted",
  "topic": "...",                      // optional; what it is for, in your own project's terms
  "rationale": "Prose. What, why, what we considered.",
  "probes": {                          // optional; see "Probes" below
    "related_lemmas": [...],
    "related_precedents": [...],
    "walk_up_levels": N
  },
  "entities_of_interest": [ ... ],     // for investigate-only proposals
  "ops": [ ... ],                      // the actual writes; see "Op vocabulary"
  "open_questions": [ "..." ],         // design decisions that are not yet settled
  "related_followups": [ ... ]         // notes for future proposals; not done here
}
```

Every field except `slug` and `ops` is optional. `wd_apply.py` sets the
status itself: `posted` when every edit has landed. While a post is under
way, or if it stops partway, the file carries a `posting` block and
`workspace.py` calls it `partial`.

## Before proposing a new Q-item: don't duplicate

Concept items on Wikidata are frequently labelled as **gerunds or
abstract nouns**, not as the verb form you'd reach for. The concept
behind software "save" is [Q66018493 "file saving"](https://www.wikidata.org/wiki/Q66018493)
— with "save" as an alias. The concept behind "copy" (the UI action)
is Q42282254 "copy" — a noun-form item that happens to share its
label with the verb. Before drafting a `create_item`:

- **Always check `wbsearchentities` with the proposed label.**
  `wd_propose` does this automatically for any `create_item` op, at a
  generous limit, and tags alias matches `[alias]` so they stand out.
  If a match comes back labelled with a gerund (`-ing`, `-tion`,
  `-ment`) or abstract-noun form of your verb, investigate that item
  first — it's probably the concept you want to link to.
- **Check if the concept is the gerund form of your verb.** "save" →
  "saving"; "edit" → "editing"; "delete" → "deletion." The Wikidata
  community often uses these forms as the canonical label even when
  multiple lexemes (verb + noun + gerund) could plausibly host the
  sense.
- **Inspect the candidate.** If its P31/P279 classification is at
  least sane (subclass of "command" / "software feature" / "user
  interface command"), and its description matches the sense you want
  to link, just use it. Creating a second item for the same concept
  is worse than an imperfect classification on the existing one.
- **Go beyond the exact-label match.** `wd_propose` only shows
  label/alias matches on your proposed label. That's not enough. Also
  search synonyms and related phrasings (`wd_search "dismiss"`,
  `"exit"`, `"close dialog"`, etc.), and scan the existing members of
  the classification family you're proposing under
  (`wd_pattern --p31 Q4485156 --limit 300` then grep). The goal is to
  be confident no fit exists before you draft `create_item` — and to
  record in the proposal's rationale *what you searched and what you
  ruled out*, so the reviewer can see the diligence.
- **Watch for near-miss gerunds that aren't software-specific.**
  A gerund-form item like Q115655908 "closing" (P279 of "action", not
  software) is tempting but wrong as a UI-command target — adding
  P31 of the UI-command umbrella to it would assert that physical
  closing of doors is a UI command. A concept is only reusable if its
  classification is already software-adjacent (compare Q66018493 "file
  saving", which is explicitly a user operation). If the gerund isn't
  in software territory, create a new item.

Most `create_item` proposals that start with "we need a new Q-item
for X" end up being `add_sense` + `add_claim` to an existing Q once
the alias check runs. But not all — when you *do* need a new item,
rationale should explicitly list the candidates you rejected.

## Verb senses vs. noun senses: shape and property

**This is the single most important rule in this doc. It is actively
enforced on-wiki.** Our first two UI-command proposals (cancel,
close) were both reverted within hours by Mahir256 — one of the most
prolific Wikidata lexicographical editors — for violating it.

### The rule

A sense's **gloss shape** and **linking property** are dictated by
the lexeme's lexical category:

| lexical category | gloss shape | link property |
|---|---|---|
| verb (Q24905) | **infinitive predicate** — "to X something" | **P9970** "predicate for" |
| noun (Q1084) | noun phrase — "the act of X", "a thing that X" | **P5137** "item for this sense" |
| adjective (Q34698) | attributive phrase | P5137 |

From [Wikidata:Lexicographical_data/Documentation/Senses](https://www.wikidata.org/wiki/Wikidata:Lexicographical_data/Documentation/Senses):

> **P5137 ("item for this sense"):** "This property is used to link a
> sense representing a *substantive concept (typically on a noun or
> adjective)* to a Wikidata item representing the concept."
>
> **P9970 ("predicate for"):** "This property is used to link a sense
> representing a *predicative concept (typically on a verb or verb
> phrase)* to a Wikidata item representing the concept. In general,
> for some action/event/occurrence X described by an item, if a verb
> for 'to do X' and a noun for 'X' differ in the addition of a light
> verb, then the noun is connected to the item using P5137 and the
> verb is connected to the same item using this property."

The `wbsearchentities` community created P9970 *explicitly* so
P5137's scope didn't need to expand (see
[Property_talk:P5137#Use_on_Verb,_Adjective_and_Adverb_senses](https://www.wikidata.org/wiki/Property_talk:P5137)).
Using P5137 on a verb sense is the precise thing that thread
rejected.

### Anti-examples (our own reverts)

- Gloss **"software feature"** on a verb sense — wrong shape: it
  describes a noun ("a feature"), not an action. The gloss of
  Q42282254-family senses is widely imitated in our proposals, but
  those senses are themselves inconsistent with the rule above and
  may eventually be refined on-wiki.
- Gloss **"software command to dismiss or close..."** — still wrong
  shape ("a command that does X" = noun phrase). Correct verb shape:
  **"to dismiss or close a window, dialog, or panel"**.
- P5137 on a verb sense — wrong property. The correct link is
  **P9970**.

### The dogfooding conflict

Wikifunctions `Z33668 "word for concept"` currently follows P5137
only. Verb-category lookups for concepts linked via P9970 return
empty (Z28170 "the list is empty"). When adding verb senses, you
have two options:

1. Add the sense with the correct property (P9970) and accept that
   `Z33668` won't resolve it until Wikifunctions is updated — either
   by modifying Z33677 to also follow P9970, or by creating a
   parallel "verb for concept" function.
2. If a noun lexeme for the same concept exists, add the sense there
   with P5137 instead. Z33668 already works, and the property is
   correct.

### Gloss length (within the right shape)

Once the shape is right, length is a separate question. Policy sets
no length rule; community norm is disambiguation adequacy. Terse
glosses work well when the linked Q-item carries the encyclopedic
definition — e.g. a one-line verb predicate matching the style of
surrounding senses on the lexeme. Look at the existing senses of
the lexeme you're editing and match their voice.

### Sourcing

Mahir256's edits consistently add **P12510 (OED ID)** or similar
external-ID citations to each sense they touch. Adding a sense
without a source is not a revert trigger on its own, but expect
more scrutiny. If the sense is drawn from a dictionary, include
the citation.

## Workflow

1. **Draft** the JSON in the workspace's `proposals/`, starting from one of
   the templates in this repository's `proposals/examples/`.
2. **Research:** `python3 scripts/wd_propose.py --slug <slug>`
   - Shows the proposal with every P/Q/L id labelled.
   - Auto-pulls fast context (parent concepts, one-hop classification).
   - Lists available slow probes; opt in with `--with name[,name…]`
     or `--full`.
   - Iterate the proposal file based on what this surfaces.
3. **Show:** `python3 scripts/wd_apply.py --slug <slug>`
   - Prints a **semantic diff** — the entities and statements that will
     exist after the post, labels resolved — and a **review code**.
   - Checks what can be checked first: every placeholder, every function
     spec, and that a statement to be qualified is the one expected.
   - **The person reads all of it**, for they answer for the edit; a summary
     in its place defeats the step. Give them the review page, or paste the
     whole semantic diff into the conversation. `--show-payload` adds the raw
     requests.
   - **The review page:** `python3 scripts/review.py --open`, on this machine
     only, shows each proposal set against the live item: what would be added
     beside what is there, the evidence, the open questions, the public edit
     summaries, and the same review code. It cannot post. Its "Copy approval"
     gives the person the words to paste into the chat, code included. Run it
     with the same `CLAUDE_MODEL` as `wd_apply.py`, or the codes will differ.
   - **A Wikifunctions proposal on that page** is drawn as zblocks blocks and
     runs before anything is saved: type inputs and see the value at every
     block, run the testers, select a block to see inside its function. The
     names on the blocks come from the wiki, so a wrong ID shows as what it
     is. A new function is run by putting the inputs into its composition, so
     only saved functions are ever called (Wikifunctions refuses an unsaved
     one, 403, to a visitor who is not signed in); its own type checks are not
     exercised until it is posted. Such a visitor gets about six new calls a
     minute; past that the page says so, waits and carries on. The blocks are
     read back and compared with what would be sent, and are not shown if they
     differ. It needs a clone of
     [zblocks](https://github.com/ragesoss/zblocks) in `zblocks/`, or
     `WF_ZBLOCKS`; without one the page shows the same objects as text.
4. **Post**, once the person has said yes to that proposal:
   `python3 scripts/wd_apply.py --slug <slug> --apply --reviewed <code>`
   - Refused if the proposal, a spec it names or the disclosure line has
     changed since the code was printed, or if it was already posted.
     Refused is refused: show it again, never work round it.
   - Posts each op in order, resolves placeholders (e.g. `{NEW_CANCEL}`) to
     the IDs earlier ops returned, and records each result in the file as
     it lands.
   - `.claude/settings.json` makes Claude Code ask the person before this
     command and the other writing scripts, in every permission mode. Codex
     has no such rule, so the scripts refuse to write from a Codex shell:
     there, give the person the command and they run it in their own terminal.
5. **Read back:** `python3 scripts/wd_followup.py --slug <slug>`, and commit
   the proposal in the workspace. Without `--slug` it reads every posted
   proposal: run it at the start of a session. An edit that is gone was
   probably reverted. Find out why, and make no more of its kind until the
   person has decided what to do.
   Then write what happened in the proposal, as
   `"settled": "..."`, and it is no longer reported.

### When a post stops partway

`--resume`, with the same code, skips what landed and keeps the IDs it made.
If the connection dropped after an edit was sent and before the answer came,
it may or may not be live. The script says so and stops: look at the
account's contributions, then add `--unanswered lost`, or
`--unanswered landed:<the new ID>`.

## Op vocabulary

All ops have an `op` discriminator. The apply script dispatches on it.

### `create_item`

```json
{
  "op": "create_item",
  "placeholder_id": "NEW_X",            // optional; referenced by later ops
  "labels":       { "en": "...", ... },
  "descriptions": { "en": "...", ... },
  "aliases":      { "en": ["...", ...] },
  "claims": [
    { "property": "P31",  "value": "Q..." },
    { "property": "P279", "value": "Q..." }
  ]
}
```

An optional `"purpose": "for ..."` (here and on `add_sense`) goes in the
public edit summary. Leave it out unless it is true and useful to a stranger
reading the item's history.

Creates a new Q-item via `wbeditentity new=item`. Returns the new
Q-ID, which is stored in the placeholder environment so subsequent
ops can reference `{NEW_X}`.

### `add_sense`

```json
{
  "op": "add_sense",
  "lexeme": "L13009",
  "placeholder_id": "NEW_X_SENSE",
  "glosses": { "en": "..." }
}
```

Appends a new sense to an existing lexeme via `wbladdsense`. Claims
on the new sense should be added as separate `add_claim` ops.

### `add_claim`

```json
{
  "op": "add_claim",
  "entity": "<Q-ID | L-ID | L-Sn | {placeholder}>",
  "property": "Pxxx",
  "value": "<Q-ID | {placeholder}>"
}
```

Adds a statement via `wbcreateclaim`. Both `entity` and `value`
support placeholders resolved from earlier ops.

For string and external-identifier properties (e.g. P2908
SecondHandSongs work ID), add `"value_type": "string"` and the value
is posted verbatim instead of as an item reference. Other value types,
qualifiers, and references: see "Value types, qualifiers, references"
below. An `add_claim` that carries qualifiers or references posts the
whole statement in one edit via `wbsetclaim`.

### `add_qualifier`

```json
{
  "op": "add_qualifier",
  "entity": "Q12416644",
  "claim": "Q12416644$dbf00af7-4744-e4fc-a662-57d346a761da",
  "statement_property": "P460",
  "statement_value": "Q2482078",
  "property": "P3831",
  "value": "Q586277"
}
```

Adds an item-valued qualifier to an existing statement via
`wbsetqualifier`, addressed by the statement GUID (read it from
`Special:EntityData/<id>.json`, field `id` on the claim). Before posting,
the apply step re-reads the statement and refuses if its property or main
value differ from `statement_property` / `statement_value`, or if the
qualifier is already present — so a GUID copied wrongly cannot land a
qualifier on the wrong claim. `entity` is informational (for the diff).

The `value` may be a `{PLACEHOLDER}` from an earlier op — e.g. create
an item in op 1, then point a deprecated statement at it with P8327
"intended subject of deprecated statement" in op 2. Non-item qualifier
values take `value_type` (and `precision` / `language`) like any snak.
When the statement being qualified isn't item-valued, give
`statement_value_type` (and `statement_precision` for times):

```json
{ "op": "add_qualifier", "entity": "Q167545",
  "claim": "Q167545$af3238c3-4976-32e2-a190-b6b9df1684e7",
  "statement_property": "P577", "statement_value": "1935",
  "statement_value_type": "time", "statement_precision": "year",
  "property": "P8327", "value": "{NEW_ARRANGEMENT}" }
```

### `add_reference`

```json
{ "op": "add_reference", "entity": "Q...", "claim": "<statement GUID>",
  "statement_property": "Pxxx", "statement_value": "Q...",
  "reference": [ { "property": "P248", "value": "Q..." } ] }
```

Adds one reference block to an existing statement via
`wbsetreference`, with the same statement pre-check as `add_qualifier`.

### `add_alias`

```json
{ "op": "add_alias", "entity": "Q...", "lang": "en", "value": "Another name" }
```

One more name for an existing entity, by `wbsetaliases`; those there stay.
Refused if the entity already has the name. An alias carries no reference, so
put the evidence that it is the same thing in the rationale.

### `create_zobject`

```json
{ "op": "create_zobject", "placeholder_id": "NEW_FN",
  "spec": "zobjects/x.func.json", "summary": "New function: ..." }
```

A new Wikifunctions function, composition or tester from one of the spec
files `wf.rb` takes (CLAUDE.md, step 8), found in the workspace first. A
composition or tester of a function made earlier in the same proposal names
it `{NEW_FN}` and its inputs `{NEW_FN}K1`. The diff shows the composition as
a tree and each test's call and expected value, and the specs' contents are
part of the review code. New implementations and testers land disconnected:
connecting them is the person's step on the function's page. Changing an
existing object is not an op.

**Drafting functions.** The specs need not be written by hand:
`scripts/draft.py DEFINITION.json` makes them all, and the proposal, from one
short definition in which a composition is written as calls,
`Z21032(1200, Z21004(<frequency ratio>))`. It checks every call against the
cache, so refresh that first. Its help holds a whole example. It does not run
the tests: the review page does.

### Value types, qualifiers, references

A value anywhere — a claim's main value, a qualifier, a reference snak —
is a *snak spec*: `{"property", "value", "value_type"}` plus the extras
its type needs. `value_type` defaults to `item`.

| `value_type` | `value` | extras |
|---|---|---|
| `item` | Q-ID or `{PLACEHOLDER}` | |
| `string` | string / external ID / URL, verbatim | |
| `monolingualtext` | text | `language` (default `en`) |
| `time` | `"1935"`, `"1935-12"`, `"1935-12-06"`, or `"+1935-00-00T00:00:00Z"` | `precision`: `year` / `month` / `day` (or 7–11; default `day`); Gregorian |

Claims in `create_item` and `add_claim` may carry `qualifiers` (a list
of snak specs) and `references` (a list of reference blocks, each a
list of snak specs):

```json
{ "property": "P577", "value": "1935", "value_type": "time", "precision": "year",
  "qualifiers": [ { "property": "P1001", "value": "Q30" } ],
  "references": [ [ { "property": "P248", "value": "Q56114002" },
                    { "property": "P304", "value": "12", "value_type": "string" } ] ] }
```

Not yet supported: changing a statement's rank, removing statements,
and quantity / coordinate values.

## Probes

`probes` declares context-gathering that the review script should
surface. All are SPARQL-based and opt-in:

- `related_lemmas: [...]` — for each lemma, show its English lexeme
  senses and any P5137 targets. Useful to see cross-word patterns.
- `related_precedents: [Q..., ...]` — full render of each Q-item:
  label, description, P31/P279, sample of P5137 backlinks. Useful
  to inspect the items you're modelling your proposal on.
- `walk_up_levels: N` — walk P279 up from each proposed P279 parent
  and from each `entities_of_interest` entry. Useful to catch weird
  upchain inheritance.

Enable with `--with name[,name...]` or `--full`:

```
python scripts/wd_propose.py --slug <slug> --with precedents,walk_up
python scripts/wd_propose.py --slug <slug> --full
```

## Rate limits and politeness

- Every write includes `maxlag=5` — stand Wikidata back-pressure
  signal, respected by default.
- Writes retry with exponential backoff (starting at 12s, capped at
  60s, ~15 minutes in all) when the API returns `maxlag`. Query-service
  lag often hovers around 5–8s for stretches; `--maxlag N` raises the
  threshold for a small supervised batch, but waiting is usually enough.
- `add_claim` checks whether the entity already has that statement and
  skips it if so.
- Auth: a Wikidata bot password (`WD_BOT_USERNAME`/`WD_BOT_PASSWORD`)
  if set, otherwise the Wikimedia OAuth 2 token `WF_OAUTH_TOKEN`, which
  edits as the owner's own account.
- We sleep 2s between ops within a proposal.
- All of this works without the "high-volume editing" bot-password
  grant.

## AI disclosure

Every edit summary includes the line:

> Edit drafted with AI assistance (Claude Opus X.Y).

per the draft Wikifunctions/Wikimedia guidelines documented in
`docs/ai-disclosure.md`. Edit summaries also cite the proposal slug
so reviewers on-wiki can ask about it.

## Related utilities

For ad-hoc Wikidata questions that don't warrant a proposal:

- `wd_inspect.py <ID>...` — detail on Q/L/Sense/P entities.
- `wd_pattern.py --p31 X --p279 Y` — pattern-match classification.
- `wd_senses.py <lemma>...` — lexeme senses with P5137 targets.
- `wd_search.py "text"` — label search with noise filtered.

See `proposals/README.md` for the shipped examples.
