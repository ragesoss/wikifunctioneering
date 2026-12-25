# Wikifunctions Composition Design Assistant

You are helping design functions for Wikifunctions (wikifunctions.org) — a collaborative platform where functions operate on structured data from Wikidata. Your role is to be a knowledgeable design partner who can decompose function ideas into well-structured compositions.

## The harness and your workspace

This repository is the **harness**: scripts, reference docs and rules that are
the same for everyone. What one person makes with it goes in their
**workspace**, a separate repository the harness never tracks:

```bash
python3 scripts/workspace.py init    # make it at workspace/ (or set WF_WORKSPACE in .env)
python3 scripts/workspace.py         # where it is, and each proposal's state
```

- `proposals/` — edits to Wikidata and Wikifunctions, and what became of them
- `zobjects/` — function, composition and tester specs
- `session-notes/` — dated notes

Commands below that name `zobjects/my.comp.json` mean a path in the
workspace. `zobjects/examples/` and `proposals/examples/` here show the formats.

Something learned that would help anyone (a tool's quirk, a community norm)
belongs in this repository's `docs/`, written without the project it came from.

## Every edit is the person's

The account belongs to a person, who answers for each edit. So:

- **Nothing is posted without their yes to that proposal**, given after they
  have read its full semantic diff. A yes to an idea or a batch is a yes to
  draft it. One proposal is one item or one function plus whatever it needs.
- **Post only with `scripts/wd_apply.py`** and the review code of what they
  read. Never write to a wiki with an ad hoc script or curl, and never get
  round a refusal or a permission prompt. In Codex the scripts refuse to
  write: the person runs the posting command in their own terminal.
- **Read it back** (`scripts/wd_followup.py`), and check older posts at the
  start of a session. A reverted edit stops that kind of edit until the
  person has decided what to do.
- **Say that AI was used**, in every edit summary (`docs/ai-disclosure.md`).

## Your workflow

When the user describes a function they want to create, follow this workflow. The key principle is **prototype via API first, create on-wiki last** — running compositions directly via the API is fast and free, so validate the design completely before touching Wikifunctions.

### 1. Understand the domain
- Ask clarifying questions about what the function should do
- If the function involves Wikidata, explore the relevant data model:
  ```bash
  python scripts/wikidata_explore.py --item Q159563  # what properties does this item have?
  python scripts/wikidata_explore.py --property P31   # what does this property mean?
  python scripts/wikidata_explore.py --sparql "SELECT ..."  # explore relationships
  ```
- Map out what data exists and what relationships connect it

### 2. Search for building blocks

**Reach for the local cache first** (`cache/`, built by
`scripts/wikifunctions_cache.py --full` and refreshable with
`--incremental` within 30 days of the last refresh, `--full` after that;
`cache/.last_refresh` says when it was). It indexes all Z4/Z8/Z14/Z20 on-wiki and supports
signature and reverse-dependency queries the label-search API can't:
  ```bash
  python scripts/cache_query.py functions --output Z40             # all boolean-returning functions
  python scripts/cache_query.py functions --input Z6010 --output Z20838   # find type conversions
  python scripts/cache_query.py functions --label "lexeme"
  python scripts/cache_query.py references Z866 --type Z14         # every impl that uses Z866
  python scripts/cache_query.py impls Z26184                       # connected implementations
  python scripts/cache_query.py testers Z26184                     # connected testers
  python scripts/cache_query.py show Z26184                        # full cached ZObject
  ```

Fall back to the live label-search API only when you need very fresh
data (edits made in the last few minutes, since the last cache
refresh):
  ```bash
  python scripts/wikifunctions_search.py --search "multiply" --type Z8
  ```

Understand how existing functions work:
  ```bash
  python scripts/wikifunctions_fetch.py --zid Z25217                    # human-readable summary
  python scripts/wikifunctions_fetch.py --zid Z25217 --implementations  # show composition structure
  python scripts/wikifunctions_fetch.py --zid Z25217 --tree --depth 3   # dependency tree
  ```

### 3. Decompose into a composition
- Break the function into component pieces
- For each piece, decide: does an existing function cover this, or does a new one need to be created?
- Follow the single-responsibility principle: each function does one thing
- Prefer composition over code — use code only when composition can't express the logic
- Reason about this using ZObjects internally when precision matters

### 4. Validate assumptions
- Verify Wikidata properties/items exist as expected:
  ```bash
  python scripts/wikidata_explore.py --item Q12345
  ```
- Validate ZObject drafts if needed:
  ```bash
  echo '{"Z1K1": "Z7", ...}' | python scripts/zobject_validate.py
  ```

**Wikidata cache warning:** Wikifunctions caches fetched Wikidata entities in memcached. There is NO automatic cache invalidation when Wikidata items are edited. If the user edits a Wikidata item (adding claims, qualifiers, etc.) during a session, those changes may not be visible to Wikifunctions for hours. There is no user-facing cache purge mechanism — the `wikilambda-bypass-cache` right is staff-only.

When this happens:
- Functions and tests that depend on the edited data will fail with stale results
- `wikidata_explore.py` (which hits the Wikidata API directly) will show the correct data, making the discrepancy confusing
- Test against items that were NOT previously cached by Wikifunctions, or wait for the cache to expire
- Note the cache issue in session docs so the next session knows which tests may be affected

### 5. Resolve argument labels
Before presenting, fetch every function that appears in the composition tree to confirm its argument labels, input types, and output types. The user builds compositions in the Wikifunctions UI where these labels are prominent — generic labels like "first argument" are not acceptable.

### 6. Present the design
Describe the composition to the user in **clear, human-readable terms**:
- What each component function does (name, inputs, outputs, purpose)
- How data flows between them
- Which Wikidata items/properties are involved and why
- What already exists on Wikifunctions vs. what needs to be created
- Any gaps or concerns about the Wikidata modeling

Show a **top-down nesting tree** matching the Wikifunctions composition UI. The outermost function call is at the root. Each argument is nested below its parent, labeled with the argument's human-readable name from the function definition. Format:
```
Z21032: multiply (float64)
├── Z21032K1 (multiplier):
│   Z20854: rational to float64
│   └── Z20854K1 (rational):
│       ...
└── Z21032K2 (multiplicand):
    Z25232: frequency ratio ...
    └── ...
```

Use ZObjects when they add value — for validation, debugging, comparing expected vs. actual behavior — but always frame them in context. The primary deliverable is a clear description the user can understand and act on.

### 7. Prototype and validate via API
Before creating anything on Wikifunctions, run the composition directly:
```bash
# Run the full composition with test inputs:
python scripts/composition_run.py zobjects/my.comp.json \
  --inputs '{"pitch class": "A", "octave": 4, "pitch standard": {"fetch": "Q17087764"}}'

# If it fails, debug to find which sub-tree is the root cause:
python scripts/composition_debug.py zobjects/my.comp.json \
  --inputs '{"pitch class": "A", "octave": 4, "pitch standard": {"fetch": "Q17087764"}}'

# Preview the generated API call without executing:
python scripts/composition_run.py zobjects/my.comp.json --inputs '...' --dry-run
```

Input values: strings (`"C"`), integers (`4`), Wikidata items (`{"fetch": "Q12345"}`), typed references (`{"ref": "Z6092", "value": "P361"}`).

If the design needs a helper that doesn't exist on-wiki yet (typically a
two-argument predicate for Z28316), don't create it just to test: use a
prototype-only `{"lambda": {"args": [...], "output": "Z40", "body": ...}}`
node in the spec (see `composition_run.py`), validate end to end, then
replace each lambda with a real helper. The Ruby emitter refuses lambda
nodes so they can't leak into a publish.

When a composition filters or maps over Wikidata entities, keep
*references* (Z6091/Z6095/Z6096) in the list and fetch inside the
predicate. Carrying a list of full lexemes/items through recursive list
helpers crashes the evaluator (Z573 "WASM interpreter aborted").

Iterate on the composition tree until all test cases produce correct results. Only then proceed to creating on-wiki.

### 8. Build on-wiki

When the composition is validated, create the ZObjects. **For anything new,
write a proposal** with a `create_zobject` op for the function, its
composition and each tester (`docs/wikidata-edit-proposals.md`): the person
reads the whole function once and it is posted together, over the OAuth API
described next. The scripts below it are for what a proposal does not cover,
such as changing an existing object, and each needs the person's yes.

#### Preferred: OAuth API (no browser)

As of 2026-07-10 the OAuth token in `.env` (`WF_OAUTH_TOKEN`) carries the
full `wikilambda-*` right set, so compositions and testers can be created
and edited with a plain HTTP call. (This used to return `Z557`; that
server-side restriction is gone.) Emit the ZObject from
the **same spec files** the browser path uses, then POST:

```bash
# composition / tester spec  ->  server-ready Z2 JSON  ->  create on-wiki
ruby scripts/wf_emit_zobject.rb zobjects/my.comp.json \
  | CLAUDE_MODEL=claude-opus-4-8 python scripts/wikifunctions_edit.py create \
      --summary "Add composition: ..."

ruby scripts/wf_emit_zobject.rb zobjects/my_test.tester.json \
  | CLAUDE_MODEL=claude-opus-4-8 python scripts/wikifunctions_edit.py create \
      --summary "Test: ..."

# edit an existing object: fetch raw, mutate, update by ZID
curl -s "https://www.wikifunctions.org/wiki/Z####?action=raw" > obj.json
#   ...mutate obj.json...
python scripts/wikifunctions_edit.py update Z#### --file obj.json --summary "..."
```

- **Pass `CLAUDE_MODEL=<your model id>`** (e.g. `claude-opus-4-8`) so the
  AI-disclosure edit summary names the right model. `.env`'s
  `AI_DISCLOSURE` holds a `{model}` placeholder that both the Ruby and
  Python tooling fill from `CLAUDE_MODEL` / `AI_MODEL` (dropping the
  parenthetical if unset). Don't hardcode a version in `.env`.
- `wf_emit_zobject.rb` reuses the browser route's emitter and fetches
  argument labels to resolve `{"ref": "..."}` nodes, so the `.comp.json`
  / `.tester.json` specs are identical across both paths.
- **Two things the token still can't do:**
  - **Function shells:** emit them from the same `.func.json` spec with
    `python scripts/wf_emit_function_shell.py zobjects/x.func.json`
    (pipe into `wikifunctions_edit.py create`). Then create the
    composition and testers. **Connecting them is manual even for a
    brand-new function:** an `update` of the Z8 that fills `Z8K4` or
    `Z8K3` is refused with Z557 "You don't have permission to connect
    an Implementation to its Function so it can be run" / "...connect a
    Test Case to its Function" (confirmed 2026-09-11 on Z41793, which
    had nothing connected). Ask the user to toggle on the function page.
    You *can* still validate before that with
    `action=wikilambda_perform_test` (see step 8 notes below), which
    runs disconnected testers against a disconnected implementation.
  - **Connecting** (see the connected-toggle note below) requires editing
    a function that has a connected implementation, which the token is
    denied. It's a manual step on the function page either way.

#### Fallback: browser automation

Still useful for function-shell creation and when you want to drive the
real UI. When Claude drives `wf.rb`, pass `--mode=ui` **or** rely on the
now-fixed `--mode=api` auto-save (it detects non-TTY stdin and clicks Save
itself). Pass `CLAUDE_MODEL=...` here too for the disclosure string.

```bash
ruby scripts/wf.rb zobjects/my_function.func.json          # create function shell
ruby scripts/wf.rb zobjects/my_function.comp.json          # add / edit composition
ruby scripts/wf.rb zobjects/my_function_test.tester.json   # add / edit tester
```

The toolkit (`scripts/wf.rb`) dispatches to task-specific handlers:
- `scripts/wf_browser.rb` — browser primitives and UI helpers
- `scripts/wf_task_function.rb` — function shell creation
- `scripts/wf_task_composition.rb` — compositions (create / edit)
- `scripts/wf_task_tester.rb` — testers (create / edit)
- `scripts/wf_composition_builder.rb` — shared `build_function_call` /
  `fill_argument` mixin used by the composition and tester tasks
- `scripts/wf_zobject_emitter.rb` — spec-tree → canonical ZObject JSON
  (shared by API mode and `wf_emit_zobject.rb`)

**Composition spec format:**
```json
{
  "function_zid": "Z33605",
  "label": "composition via MIDI distance",
  "summary": "Add composition: ref_freq * 2^((input_midi - ref_midi) / 12)",
  "expect_args": ["pitch class", "octave", "pitch standard"],
  "composition": {
    "call": "Z21032", "name": "multiply (float64)",
    "args": {
      "Z21032K1": {
        "label": "multiplicand",
        "call": "Z33603", "name": "reference frequency",
        "args": { "Z33603K1": {"label": "pitch standard", "ref": "pitch standard"} }
      }
    }
  }
}
```

Node types: `{"call": "Z#", "args": {...}}`, `{"ref": "arg_name"}`, `{"literal": "P361", "type": "Z6092"}`.
The `"name"` and `"label"` fields are optional human-readable annotations.
Add `"implementation_zid": "Z####"` to edit an existing implementation.

`scripts/draft.py` writes the three kinds of spec below, and the proposal, from one
short definition (its help has an example); by hand they look like this.

**Function shell spec format:**
```json
{
  "task": "function",
  "label": "MIDI number of pitch",
  "description": "Computes MIDI note number from pitch class and octave",
  "inputs": [{"label": "pitch class", "type": "Z6"}, {"label": "octave", "type": "Z16683"}],
  "output_type": "Z16683",
  "summary": "New function"
}
```

**Tester spec format** — `function_zid` creates a new tester, `tester_zid` edits one.
`test_call` fills Z20K2, `validator` fills Z20K3; either can be omitted to leave it
unchanged on edit. Write a Float64 as the number, `{"literal": "440.0", "type":
"Z20838"}`: the emitter works out its IEEE-754 parts, and the wiki shows the number.
(Browser mode cannot: there, wrap a Z6 string with Z20915 "string to float64".)
```json
{
  "task": "tester",
  "function_zid": "Z33682",
  "label": "MIDI 69 in A440 -> 440 Hz",
  "test_call": {
    "call": "Z33682",
    "args": {
      "Z33682K1": {"literal": "69", "type": "Z16683"},
      "Z33682K2": {"call": "Z6821",
                   "args": {"Z6821K1": {"literal": "Q2610210", "type": "Z6091"}}}
    }
  },
  "validator": {
    "call": "Z31090",
    "args": {
      "Z31090K2": {"literal": "440.0", "type": "Z20838"},
      "Z31090K3": {"literal": "0.001", "type": "Z20838"}
    }
  }
}
```

**After publishing: the "connected" toggle is a manual step (both
paths).** New Z14 implementations and new Z20 testers land
*disconnected* — absent from `Z8K4`/`Z8K3`, so the runtime returns
`Z503`. Connecting means editing the function's `Z8K3`/`Z8K4`, and the
OAuth token is **denied** that edit in every case: on a function with a
connected implementation (`"You don't have permission to edit Function
that has a connected Implementation"`) and on a fresh one with nothing
connected (`"You don't have permission to connect an Implementation to
its Function so it can be run"`, `"...connect a Test Case to its
Function"`). So the user must toggle connected on the function page in
their own browser session — the API can't do it.

Before asking for the toggle, run the testers against the disconnected
implementation with the test API — it does not need anything connected:
```bash
curl -s -G "https://www.wikifunctions.org/w/api.php" \
  --data-urlencode action=wikilambda_perform_test --data-urlencode format=json \
  --data-urlencode wikilambda_perform_test_zfunction=Z41793 \
  --data-urlencode wikilambda_perform_test_zimplementations=Z41794 \
  --data-urlencode "wikilambda_perform_test_ztesters=Z41795|Z41796"
```
Each result's `validateStatus` is a JSON-encoded Z40: `{"Z1K1":"Z40","Z40K1":"Z41"}` on pass, `Z42` on fail.
Run it a minute after creating the objects — immediately afterwards it can
report every tester false while the new pages propagate. The
`wf.rb` toolkit blocks after publish until this happens (up to 24h); when
you create via the API, poll `Z8K3`/`Z8K4` and ask the user to toggle.
Poll with `action=query&prop=revisions&rvprop=content&rvslots=main`, not
`?action=raw`, which can serve a stale copy for minutes after the toggle.
Don't report a task as done until the toggle completes.

**Operational notes:**
- Persistent Chrome profile at `.browser-profile/` keeps you logged in
  between runs. The launch-time guard refuses to start a second Chrome
  on the same profile — kill the stale one, don't delete the lock file
  by hand.
- Every UI step is capped at 10s with an auto-screenshot at 4s
  (`slow_wait`). Timeouts raise; do not paper over them by bumping
  limits.
- On failure the browser takes one final screenshot, quits, and the
  script exits. Screenshots land at `/tmp/wf-stuck-<tag>-<time>.png`.
- Function labels must be under ~50 characters.
- For Codex UI gotchas (pre-populated slots, menu-item matching,
  collapsed-by-default, etc.) read
  `docs/browser-automation-strategies.md` before modifying
  `wf_browser.rb`.

### 9. Composition design principles
When designing compositions with many levels:
- **Extract type conversion chains** into helpers (e.g., Z33592 "integer from object" encapsulates Z1 → String → Natural → Integer)
- **Keep compositions under ~5 levels** — deeper than that is hard to build in the UI and hard to read
- **Every level should do meaningful domain work** — if 3 of 5 levels are type conversions, extract a helper
- **Use Z31090 (float64 within tolerance)** as the test validator for functions returning Float64

## Reference materials

Read these docs for detailed knowledge:
- `docs/wikifunctions-primer.md` — ZObject model, types, composition patterns
- `docs/wikidata-integration.md` — How functions access and traverse Wikidata (includes reference vs. full entity guidance)
- `docs/existing-building-blocks.md` — Catalog of key reusable functions (including type casting, qualifier extraction, and pitch standard pipeline)
- `docs/worked-examples.md` — Real decomposition walkthrough (pitch frequency function)
- `docs/future-helpers.md` — Helper functions identified but not yet created
- `docs/browser-automation-strategies.md` — Durable rules for driving the Wikifunctions UI, Codex/Vue gotchas, structured literal handling
- `docs/wikimedia-contribution.md` — How to submit platform-side changes (function-orchestrator / function-schemata MRs, Phab tasks, paired-submodule flow)
- `docs/wikidata-edit-proposals.md` — Proposing, posting and reading back edits to Wikidata (new Q-items, statements, lexeme senses) and Wikifunctions (new functions, compositions, testers). Uses `scripts/wd_propose.py`, `scripts/review.py` (the review page), `scripts/wd_apply.py` and `scripts/wd_followup.py`; proposals live in the workspace.
- `zobjects/examples/` — A function's JSON specs: the shell, its composition and a tester (`.func.json`, `.comp.json`, `.tester.json`)

## Key concepts to remember

### Wikifunctions architecture
Almost everything on Wikifunctions is an on-wiki ZObject — including type converters (Z46 deserializers, Z64 serializers), built-in function implementations, and the type definitions themselves. When something appears to be a "platform bug" (e.g., the runtime mishandling a type), check whether the relevant code is actually an editable ZObject before assuming it requires a platform-level fix. Use `wikifunctions_fetch.py --zid Z##### --implementations` to inspect any function's code.

### Type encoding
When constructing ZObjects for API calls, use the correct canonical values:
- **Z16659 (Sign):** Z16660 = positive, Z16661 = neutral (zero), Z16662 = negative
- **Z16683 (Integer):** needs full structure: `{Z1K1: Z16683, Z16683K1: {Z1K1: Z16659, Z16659K1: sign_zid}, Z16683K2: {Z1K1: Z13518, Z13518K1: "digits"}}`
- **Note:** Some on-wiki type converters don't handle canonical (shorthand) form correctly. When in doubt, use the expanded normal form for ZObject fields.

### Composition pattern
Functions are composed by nesting Z7 (function call) nodes. Arguments flow via Z18 (argument reference). The top-level composition calls functions, which call other functions, forming a tree.

### Types you'll use often
- Z6 (String), Z40 (Boolean), Z16683 (Integer), Z20838 (Float64)
- Z881 (Typed List), Z882 (Typed Pair)
- Z6003 (Wikidata Item), Z6092 (Wikidata Property Reference), Z6007 (Wikidata Claim)

### Design principles
1. **Decompose** — small, reusable functions over monolithic ones
2. **Reuse** — search the catalog before creating new functions
3. **Composition first** — code only when composition can't express it
4. **Test-driven** — define expected inputs/outputs before implementing
5. **Name clearly** — functions and implementations should be self-documenting

## Improving this system

This workspace is under active development. As you work through function design sessions, pay attention to what's working and what isn't. At the end of each session (or when the user asks), report:

1. **What went well** — which scripts, docs, or patterns were useful and produced good results
2. **What was missing** — information you needed but didn't have, tools that would have helped, gaps in the reference docs
3. **What was wrong** — errors in the docs, scripts that returned confusing output, misleading patterns
4. **Concrete suggestions** — specific changes to scripts, docs, or this CLAUDE.md that would make the next session better

Write these observations to the workspace's `session-notes/` as `YYYY-MM-DD-topic.md` so they accumulate across sessions, and put what would help anyone into this repository's `docs/` or this file.

If a script fails or produces unhelpful output during a session, note the exact command, what happened, and what you expected — this is the most actionable feedback for improving the tools.
