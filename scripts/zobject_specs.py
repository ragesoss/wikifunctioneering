"""Wikifunctions objects in a proposal: the `create_zobject` op.

    {"op": "create_zobject", "placeholder_id": "NEW_FN",
     "spec": "zobjects/x.func.json", "summary": "New function: ..."}

`spec` is one of the files `wf.rb` takes: a function shell, a composition or a
tester. A composition or tester of a function made earlier in the proposal
names it by its placeholder, `{NEW_FN}`, and its arguments `{NEW_FN}K1`, so a
function, its composition and its tests are read and posted as one proposal.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from wf_emit_function_shell import emit_shell

EMITTER = Path(__file__).with_name("wf_emit_zobject.rb")


def kind(spec: dict) -> str:
    if spec.get("implementation_zid") or spec.get("tester_zid"):
        raise ValueError("this spec edits an existing object; a proposal only creates new ones")
    if "inputs" in spec:
        return "function"
    if "composition" in spec:
        return "composition"
    if "test_call" in spec or "validator" in spec:
        return "tester"
    raise ValueError("not a function, composition or tester spec")


def emit(spec: dict, function_spec: dict | None = None) -> dict:
    """The object as the wiki takes it. `function_spec`: the function's own, when this proposal makes it, so its
    argument names need not be read from the wiki."""
    if kind(spec) == "function":
        return emit_shell(spec)
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["ruby", str(EMITTER), str(Path(tmp, "spec.json"))]
        Path(tmp, "spec.json").write_text(json.dumps(spec, ensure_ascii=False))
        if function_spec:
            Path(tmp, "function.json").write_text(json.dumps(function_spec, ensure_ascii=False))
            cmd.append(str(Path(tmp, "function.json")))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise ValueError((r.stderr.strip().splitlines() or ["the emitter failed"])[0])
    return json.loads(r.stdout)


def tree(node, name: str = "", depth: int = 0) -> list[str]:
    """A composition or test call as nested lines, outermost first."""
    pad = "  " * depth + (f"{name}: " if name else "")
    if not isinstance(node, dict):
        return [f"{pad}{node!r}"]
    if "call" in node:
        out = [f"{pad}{node['call']}" + (f" {node['name']}" if node.get("name") else "")]
        for key, child in (node.get("args") or {}).items():
            label = child.get("label") if isinstance(child, dict) else None
            out += tree(child, f"{key}" + (f" ({label})" if label else ""), depth + 1)
        return out
    if "ref" in node:
        return [f"{pad}the input \u201c{node['ref']}\u201d"]
    if "list" in node:
        return [f"{pad}list of {node.get('type')}"] + [ln for el in node["list"] for ln in tree(el, "", depth + 1)]
    return [f"{pad}{node.get('literal')!r} ({node.get('type')})"]


def describe(spec: dict) -> list[str]:
    what = kind(spec)
    out = [f"label:        {spec.get('label', '(none)')}"]
    if what == "function":
        out.append(f"description:  {spec.get('description') or '(none)'}")
        out += [f"input:        {i['label']} ({i['type']})" for i in spec["inputs"]]
        out.append(f"output:       {json.dumps(spec['output_type']) if isinstance(spec['output_type'], dict) else spec['output_type']}")
        return out
    out.append(f"of function:  {spec.get('function_zid')}")
    for key, title in (("composition", "composition"), ("test_call", "calls"), ("validator", "expects")):
        if key in spec:
            out += [f"{title}:"] + ["  " + ln for ln in tree(spec[key])]
    return out
