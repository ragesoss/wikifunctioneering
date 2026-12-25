#!/usr/bin/env python3
"""Draft new functions: one short definition becomes the specs and the proposal.

    python3 scripts/draft.py DEFINITION.json             # writes the specs and proposals/SLUG.json
    python3 scripts/draft.py DEFINITION.json --replace   # over a draft of the same slug, never a posted one

The definition, here of two functions that are on the wiki (Z60813 and Z60818):

    {"slug": "interval-in-cents", "topic": "Cents", "rationale": "What was searched, and why these.",
     "related_followups": ["Neither checks for zero or below."],
     "functions": [
       {"key": "RATIO", "label": "frequency ratio in cents", "description": "1200 x log2(ratio).",
        "inputs": {"frequency ratio": "Z20838"}, "output": "Z20838", "how": "1200 x log2(ratio)",
        "composition": "Z21032(1200, Z21004(<frequency ratio>))",
        "tests": [["an octave, 2, is 1200 cents", ["2"], "1200", "0.000001"]]},
       {"key": "INTERVAL", "label": "interval in cents between two frequencies", "description": "Positive upwards.",
        "inputs": {"first frequency": "Z20838", "second frequency": "Z20838"}, "output": "Z20838",
        "how": "cents of second frequency / first frequency",
        "composition": "{RATIO}(Z21033(<second frequency>, <first frequency>))",
        "tests": [["440 Hz to 880 Hz is 1200 cents", ["440", "880"], "1200", "0.000001"]]}]}

A composition is calls written out: `Z21033(a, b)`, or `{RATIO}(a)` for a function earlier in the same definition;
`<an input>`; a number; "text"; true or false; a Q or P id. What a value is written as follows from the input it is
put in: 100 becomes a Float64 or an Integer, and a Q id where a whole item is taken becomes a fetch of it. Each call is
checked against its function in the cache: how many inputs, and that what it is given is of their type.

A test is a label, the inputs, what is expected and, for a Float64, a tolerance. It reads the cache and never the
network, and posts nothing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

import workspace
from wikifunctions_cache import load_index

FLOAT = "Z20838"
CHECKS = {FLOAT: "Z31090", "Z16683": "Z16688", "Z13518": "Z13522", "Z6": "Z866", "Z40": "Z844", "Z6091": "Z19316"}
FETCH = {"Z6001": ("Z6821", "Z6091"), "Z6002": ("Z6822", "Z6092")}
LONGEST_LABEL = 50  # the wiki's own limit
TOKEN = re.compile(r'\s*(?:(?P<call>Z\d+|\{\w+\})\s*\(|<(?P<input>[^>]+)>|(?P<text>"(?:[^"\\]|\\.)*")'
                   r'|(?P<value>[QP]\d+|true|false|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?![\w.])|(?P<mark>[(),]))')


def value(text: str, wanted) -> dict:
    """A plain value as the type `wanted` is written."""
    def of(kind, pattern):
        if not re.fullmatch(pattern, text):
            raise ValueError(f"{text!r} is not a {kind}")
        return {"literal": text, "type": kind}
    if isinstance(wanted, str) and wanted in FETCH:
        zid, ref = FETCH[wanted]
        return {"call": zid, "args": {f"{zid}K1": value(text, ref)}}
    if wanted == "Z6":
        return {"literal": text, "type": "Z6"}
    if wanted == "Z40":
        return {"literal": {"true": "Z41", "false": "Z42"}[of("Z40", "true|false")["literal"]], "type": "Z40"}
    patterns = {FLOAT: r"-?\d+(\.\d+)?([eE][-+]?\d+)?", "Z16683": r"-?\d+", "Z13518": r"\d+",
                "Z6091": r"Q\d+", "Z6092": r"P\d+"}
    if isinstance(wanted, str) and wanted in patterns:
        return of(wanted, patterns[wanted])
    raise ValueError(f"{text!r} cannot be written as {json.dumps(wanted)}: give it as a call")


def parse(text: str, inputs: dict, signatures: dict, wanted) -> dict:
    """A composition, as the tree a spec holds."""
    at = 0

    def token():
        nonlocal at
        m = TOKEN.match(text, at)
        if not m:
            raise ValueError(f"not understood: {text[at:at + 40]!r}" if text[at:].strip() else "it ends too soon")
        at = m.end()
        return m

    def fits(got, slot, what):
        if "Z1" not in (got, slot) and got != slot:
            raise ValueError(f"{what} gives {json.dumps(got)} where {json.dumps(slot)} is taken")

    def expression(slot):
        nonlocal at
        m = token()
        if m["input"]:
            if m["input"] not in inputs:
                raise ValueError(f"no input <{m['input']}>")
            fits(inputs[m["input"]], slot, f"<{m['input']}>")
            return {"ref": m["input"]}
        if m["text"]:
            if slot != "Z6":
                raise ValueError(f"{m['text']} is text where {json.dumps(slot)} is taken")
            return value(json.loads(m["text"]), "Z6")
        if m["value"]:
            return value(m["value"], slot)
        if m["mark"]:
            raise ValueError(f"{m['mark']!r} where a value belongs: {text[max(0, at - 30):at]!r}")
        zid = m["call"]
        if zid not in signatures:
            raise ValueError(f"{zid} is not a function in the cache or earlier in this definition")
        sig, args = signatures[zid], {}
        name = f"{sig['label']} ({zid})"
        fits(sig["output"], slot, name)
        for i, arg in enumerate(sig["args"]):
            node = expression(arg["type"])
            args[arg["key"]] = {"label": arg["label"], **node}
            mark, last = token()["mark"], i == len(sig["args"]) - 1
            if mark != (")" if last else ","):
                raise ValueError(f"{name} takes {len(sig['args'])}: {', '.join(a['label'] for a in sig['args'])}")
        if not sig["args"] and token()["mark"] != ")":
            raise ValueError(f"{name} takes nothing")
        return {"call": sig.get("id", zid), "name": sig["label"], "args": args}

    tree = expression(wanted)
    if text[at:].strip():
        raise ValueError(f"left over after the composition: {text[at:].strip()!r}")
    return tree


def short(label: str) -> str:
    if len(label) > LONGEST_LABEL:
        raise ValueError(f"a label may be {LONGEST_LABEL} long, and this is {len(label)}: {label!r}")
    return label


def draft(definition: dict, signatures: dict) -> tuple[dict, dict]:
    """The proposal, and its specs by file name."""
    signatures, specs, ops = dict(signatures), {}, []
    slug = definition["slug"]
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        raise ValueError(f"a slug is lowercase words joined by hyphens, not {slug!r}")

    def add(name, spec, placeholder, summary):
        specs[f"zobjects/{name}"] = spec
        ops.append({"op": "create_zobject", "placeholder_id": placeholder, "spec": f"zobjects/{name}", "summary": summary})

    for f in definition["functions"]:
        key, label, inputs, output = f["key"], short(f["label"]), f["inputs"], f["output"]
        fn, new = f"{{NEW_{key}_FN}}", f"NEW_{key}"
        if f"{{{key}}}" in signatures:
            raise ValueError(f"two functions with the key {key}")
        stem = slug.replace("-", "_") + (f"_{key.lower()}" if len(definition["functions"]) > 1 else "")
        signature = {"id": fn, "label": label, "output": output,
                     "args": [{"key": f"{fn}K{i}", "label": n, "type": t} for i, (n, t) in enumerate(inputs.items(), 1)]}
        # Not in `signatures` yet, so a composition cannot call itself.
        composition = parse(f["composition"], inputs, signatures, output)
        signatures[f"{{{key}}}"] = signature
        how = short(f["how"])
        add(f"{stem}.func.json", {"task": "function", "label": label, "description": f["description"],
                                  "inputs": [{"label": n, "type": t} for n, t in inputs.items()], "output_type": output,
                                  "summary": f"New function: {label}"}, f"{new}_FN", f"New function: {label}")
        add(f"{stem}.comp.json", {"function_zid": fn, "label": how, "summary": f"Add composition: {how}",
                                  "expect_args": list(inputs), "composition": composition},
            f"{new}_COMP", f"New composition: {how}")
        if output not in CHECKS:
            raise ValueError(f"{label}: no check known for {json.dumps(output)}, so its tests are written by hand")
        check = CHECKS[output]
        for i, (title, given, expected, *tolerance) in enumerate(f["tests"], 1):
            if len(given) != len(inputs):
                raise ValueError(f"{title!r} gives {len(given)} inputs, and {label} takes {len(inputs)}")
            if (output == FLOAT) != (len(tolerance) == 1):
                raise ValueError(f"{title!r}: a Float64 answer, and no other, has a tolerance")
            wanted = {f"{check}K2": value(str(expected), output)}
            if tolerance:
                wanted[f"{check}K3"] = value(str(tolerance[0]), FLOAT)
            call = {"call": fn, "name": label, "args": {a["key"]: value(str(g), a["type"])
                                                       for a, g in zip(signature["args"], given)}}
            add(f"{stem}_test_{i}.tester.json", {
                "task": "tester", "function_zid": fn, "label": short(title), "summary": f"New tester: {title}",
                "test_call": call, "validator": {"call": check, "name": signatures.get(check, {}).get("label", ""),
                                                 "args": wanted}}, f"{new}_T{i}", f"New tester: {title}")
    return {"slug": slug, "kind": "new_function", "status": "draft", "topic": definition.get("topic", ""),
            "rationale": definition["rationale"], "related_followups": definition.get("related_followups", []),
            "ops": ops}, specs


def write(definition: dict, signatures: dict, replace: bool = False) -> list:
    proposal, specs = draft(definition, signatures)
    path = workspace.proposals_dir() / f"{proposal['slug']}.json"
    if path.exists():
        held = json.loads(path.read_text())
        if workspace.state(held) != "draft":
            raise ValueError(f"{proposal['slug']} is {workspace.state(held)}: a new draft needs another slug")
        if not replace:
            raise ValueError(f"{proposal['slug']} is drafted already; --replace writes over it")
    mine = {o["spec"] for o in held["ops"] if "spec" in o} if path.exists() else set()
    if taken := [n for n in specs if n not in mine and (workspace.root() / n).exists()]:
        raise ValueError(f"another draft's file is in the way: {', '.join(taken)}")
    for name, body in {**specs, f"proposals/{path.name}": proposal}.items():
        out = workspace.root() / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    return sorted(specs)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Draft new functions from one short definition.")
    ap.add_argument("definition")
    ap.add_argument("--replace", action="store_true", help="write over a draft of the same slug")
    a = ap.parse_args(argv)
    try:
        functions = {z: d for z, d in load_index().items() if d["type"] == "Z8"}
        if not functions:
            raise ValueError("no cache to check against: scripts/wikifunctions_cache.py --full")
        definition = json.loads(open(a.definition).read())
        names = write(definition, functions, a.replace)
    except KeyError as e:
        print(f"Not drafted: {e} is missing", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"Not drafted: {e}", file=sys.stderr)
        return 1
    print(f"Drafted {definition['slug']}: {len(names)} objects. Review it: python3 scripts/review.py, then "
          f"http://localhost:8791/p/{definition['slug']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
