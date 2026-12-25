"""The review page: everything a post would send is on it, and it can do nothing but show."""
import http.client
import json
import shutil
import subprocess
import threading
from html import escape
from pathlib import Path

import pytest

import review
import review_page
import wd_apply

GUID = "Q5$a"
ITEM_VALUE = lambda q: {"type": "wikibase-entityid", "value": {"id": q}}
LIVE = {
    "Q5": {"id": "Q5", "labels": {"en": {"value": "Down Yonder"}}, "descriptions": {"en": {"value": "a song"}},
           "aliases": {"en": [{"value": "Yonder"}]},
           "claims": {"P86": [{"id": GUID, "mainsnak": {"snaktype": "value", "property": "P86", "datavalue": ITEM_VALUE("Q7")}}],
                      "P31": [{"id": "Q5$b", "mainsnak": {"snaktype": "value", "property": "P31", "datavalue": ITEM_VALUE("Q8")},
                               "references": [{"hash": "x", "snaks": {}}]}]}},
    "Q7": {"labels": {"en": {"value": "Somebody Else"}}}, "Q9": {"labels": {"mul": {"value": "L. Wolfe Gilbert"}}},
    "P86": {"labels": {"en": {"value": "composer"}}, "datatype": "wikibase-item"},
    "P854": {"labels": {"en": {"value": "reference URL"}}, "datatype": "url"},
    "L1": {"lemmas": {"en": {"value": "yonder"}}, "senses": [{"id": "L1-S1", "glosses": {"en": {"value": "over there"}}, "claims": []}]},
}
REF = [{"property": "P248", "value": "Q77"}, {"property": "P304", "value": "172 <b>", "value_type": "string"},
       {"property": "P854", "value": "https://example.org/a?b=1&c=2", "value_type": "string"},
       {"property": "P813", "value": "2026-12-24", "value_type": "time"}]
EVERY = {"slug": "every", "rationale": "Because <script>alert(1)</script>, see Q5.", "open_questions": ["Reel or hornpipe?"], "ops": [
    {"op": "create_item", "placeholder_id": "NEW_T", "labels": {"en": "Big Sciota", "fr": "Grande Sciota"},
     "descriptions": {"en": "fiddle tune"}, "aliases": {"en": ["Big Scioty", "\"><img src=x>"]},
     "claims": [{"property": "P31", "value": "Q105543609", "references": [REF],
                 "qualifiers": [{"property": "P1476", "value": "Titre", "value_type": "monolingualtext", "language": "fr"}]}]},
    {"op": "add_claim", "entity": "Q5", "property": "P86", "value": "Q9", "references": [REF]},
    {"op": "add_claim", "entity": "{NEW_T}", "property": "P577", "value": "1921-03-05", "value_type": "time"},
    {"op": "add_claim", "entity": "Q5", "property": "P144", "value": "{NEW_T}"},
    {"op": "add_claim", "entity": "Q5", "property": "P973", "value": "javascript:alert(1)", "value_type": "string"},
    {"op": "add_alias", "entity": "Q5", "lang": "en", "value": "Way Down Yonder"},
    {"op": "add_qualifier", "entity": "Q5", "claim": GUID, "statement_property": "P86", "statement_value": "Q7",
     "property": "P3831", "value": "Q55"},
    {"op": "add_reference", "entity": "Q5", "claim": GUID, "statement_property": "P86", "statement_value": "Q7",
     "reference": [{"property": "P304", "value": "p. 99", "value_type": "string"}]},
    {"op": "add_sense", "lexeme": "L1", "placeholder_id": "NEW_S", "glosses": {"en": "a far place"}}]}


def live(ids):
    return {i: LIVE.get(i, {}) for i in ids}


@pytest.fixture(autouse=True)
def quiet(ws, monkeypatch):
    monkeypatch.setattr(wd_apply, "precheck", lambda op, env: None)


def show(proposal, reader=live):
    return review_page.page(proposal, reader, [{"slug": proposal["slug"], "state": "draft"}], "n")


def leaves(node, key=""):
    """Every value a proposal's edits hold, apart from the tool's own words for them."""
    if isinstance(node, dict):
        if node.get("value_type") == "time":
            node = {**node, "value": review_page.when(wd_apply._time_value(node["value"], node.get("precision") or "day"))}
        for k, v in node.items():
            if k not in ("op", "placeholder_id", "value_type", "precision", "claim"):
                yield from leaves(v, k)
    elif isinstance(node, list):
        for v in node:
            yield from leaves(v, key)
    else:
        yield str(node)


def test_everything_that_would_be_sent_is_on_the_page():
    assert {op["op"] for op in EVERY["ops"]} == set(wd_apply.OPS) - {"create_zobject"}  # a new kind of edit needs a place
    html = show(EVERY)
    missing = [v for v in leaves(EVERY["ops"]) if escape(v) not in html]
    assert not missing
    for op in EVERY["ops"]:
        assert escape(review_page.summary(EVERY, op, {})) in html
    assert "Reel or hornpipe?" in html and "5 March 1921" in html and "L. Wolfe Gilbert" in html


def test_an_addition_is_beside_what_the_item_has(ws):
    cards = {c.key: c for c in review_page.build(EVERY, live)}
    composers = [r for r in cards["Q5"].rows if r.statement["mainsnak"]["property"] == "P86"]
    assert [r.new for r in composers] == [False, True] and len(composers[0].added) == 2  # a qualifier and a reference
    html = show(EVERY)
    assert "Somebody Else" in html and "Already there, not touched: 1 statement" in html


def test_a_repeated_reference_is_folded_and_still_whole():
    twice = {"slug": "s", "ops": [{"op": "add_claim", "entity": "Q5", "property": p, "value": "Q9", "references": [REF]}
                                  for p in ("P86", "P676")]}
    html = show(twice)
    assert html.count("the same as reference 1 for composer") == 1 and html.count("<dd>172 &lt;b&gt;</dd>") == 2


def test_the_list_names_what_each_proposal_is_about(ws):
    (ws / "proposals" / "every.json").write_text(json.dumps(EVERY))
    reader = review.Live()
    reader.named = {"Q5": "Down Yonder", "L1": "yonder"}
    assert review.titled(review_page.workspace.survey(), reader)[0]["title"] == "Big Sciota, Down Yonder and yonder"


def test_a_statement_there_already_says_it_would_be_skipped():
    again = {"slug": "s", "ops": [{"op": "add_claim", "entity": "Q5", "property": "P86", "value": "Q7", "references": [REF]}]}
    html = show(again)
    assert "Already on the item, so this edit would be skipped, its references too" in html
    done = {**again, "status": "posted", "posted": {"posted_at": "2026-12-24T00:00:00", "ops": [], "placeholder_env": {}}}
    html = show(done)
    assert "would be skipped" not in html and 'id="copy"' not in html


def test_the_proposal_and_the_wiki_are_text_never_markup():
    html = show(EVERY)
    assert "<script>alert" not in html and "<img" not in html and "172 <b>" not in html
    assert 'href="javascript' not in html and 'href="https://example.org/a?b=1&amp;c=2"' in html


def test_the_code_is_the_posting_tools_and_is_held_back_when_it_could_not_post(monkeypatch):
    code = review_page.code_of(EVERY)
    assert f"Post every, review code {code}" in show(EVERY)

    def down(ids):
        raise OSError("HTTP Error 429")
    html = show(EVERY, down)
    assert "could not be read" in html and 'id="copy"' not in html and "Big Sciota" in html
    monkeypatch.setattr(wd_apply, "precheck", lambda op, env: "the statement has changed")
    html = show(EVERY)
    assert "the statement has changed" in html and 'id="copy"' not in html


def test_the_server_only_shows_and_only_here(ws):
    (ws / "proposals" / "every.json").write_text(json.dumps(EVERY))
    server = review.serve(0, live)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    assert host == "127.0.0.1"

    def ask(path, method="GET", name=f"localhost:{port}"):
        c = http.client.HTTPConnection(host, port, timeout=10)
        c.request(method, path, headers={"Host": name})
        r = c.getresponse()
        return r.status, r.read().decode()
    try:
        assert ask("/")[0] == 302
        assert ask("/p/every")[0] == 200
        assert ask("/code/every") == (200, review_page.code_of(EVERY))
        assert ask("/p/every", name="evil.example")[0] == 403
        assert ask("/p/..%2F..%2F.env")[0] == 404
        assert ask("/p/every", method="POST")[0] == 501
    finally:
        server.shutdown()
        server.server_close()


NUM = lambda s: {"call": "Z20915", "args": {"Z20915K1": {"literal": s, "type": "Z6"}}}
SPECS = {
    "half.func.json": {"task": "function", "label": "half </script><b>", "description": "Half of it.",
                       "inputs": [{"label": "whole", "type": "Z20838"}], "output_type": "Z20838"},
    "half.comp.json": {"function_zid": "{NEW_FN}", "label": "whole / 2", "expect_args": ["whole"], "composition": {
        "call": "Z21033", "args": {"Z21033K1": {"ref": "whole"}, "Z21033K2": NUM("2")}}},
    "half.tester.json": {"task": "tester", "function_zid": "{NEW_FN}", "label": "half of 3",
                         "test_call": {"call": "{NEW_FN}", "args": {"{NEW_FN}K1": NUM("3")}},
                         "validator": {"call": "Z31090", "args": {"Z31090K2": NUM("1.5"), "Z31090K3": NUM("0")}}}}
HALF = {"slug": "half", "rationale": "r", "ops": [
    {"op": "create_zobject", "placeholder_id": p, "spec": f"zobjects/{name}", "summary": f"New: {name}"}
    for p, name in zip(("NEW_FN", "NEW_COMP", "NEW_T"), SPECS)]}


@pytest.fixture
def half(ws):
    (ws / "zobjects").mkdir(exist_ok=True)
    for name, spec in SPECS.items():
        (ws / "zobjects" / name).write_text(json.dumps(spec))
    return review_page.objects_of(HALF, wd_apply.load_specs(HALF))


def test_wikifunctions_objects_are_on_the_page_as_they_would_be_sent(half):
    for blocks in (True, False):
        html = review_page.page(HALF, live, [], "n", blocks)
        assert "</script><b>" not in html and "a new function, a new composition and a new tester" in html
        for o in half:
            assert escape(json.dumps(o["object"], ensure_ascii=False, indent=1)) in html
        assert ('id="zobjects"' in html) == blocks == (review_page.BLOCKLY_HASH in html)
    data = review_page.page(HALF, live, [], "n", True).split('id="zobjects" nonce="n">')[1].split("</script>")[0]
    assert [o["object"] for o in json.loads(data)] == [o["object"] for o in half]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_new_function_is_run_through_its_composition_and_never_sent(half):
    code = """
import { standIns, bind, expand, testCall, typed, misfits, alike } from %s;
const [fn, comp, test] = standIns(JSON.parse(process.argv[1]));
const bodies = new Map([[comp.of, comp.value.Z14K2]]), call = testCall(test.value);
const loop = new Map([[comp.of, { Z1K1: "Z7", Z7K1: comp.of, [comp.of + "K1"]: { Z1K1: "Z18", Z18K1: comp.of + "K1" } }]]);
let why = ""; try { expand(call, loop); } catch (e) { why = e.message; }
const sig = new Map([["Z21033", { label: "divide", args: [{ key: "Z21033K1", label: "x" }, { key: "Z21033K9", label: "y" }] }]]);
console.log(JSON.stringify({ same: fn.zid === comp.of && comp.of === test.of, zid: fn.zid, key: fn.value.Z8K1[1].Z17K2,
  sent: expand(call, bodies), typed: typed(test.value.Z20K2[fn.zid + "K1"]), why, wrong: misfits(comp.value.Z14K2, sig),
  alike: [alike({ a: 1, b: ["Z41"] }, { b: [{ Z1K1: "Z40", Z40K1: "Z41" }], a: 1 }), alike({ a: "Z1K1" }, { a: "Z1K2" })] }));
""" % json.dumps(str(Path(review.__file__).with_name("review_run.js")))
    r = subprocess.run(["node", "--input-type=module", "-e", code, "--", json.dumps(half)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    num = lambda s: {"Z1K1": "Z7", "Z7K1": "Z20915", "Z20915K1": {"Z1K1": "Z6", "Z6K1": s}}
    assert out["same"] and out["key"] == out["zid"] + "K1" and out["typed"] == "3"
    assert out["sent"] == {"Z1K1": "Z7", "Z7K1": "Z31090", "Z31090K2": num("1.5"), "Z31090K3": num("0"),
                           "Z31090K1": {"Z1K1": "Z7", "Z7K1": "Z21033", "Z21033K1": num("3"), "Z21033K2": num("2")}}
    assert "calls itself" in out["why"]
    assert out["alike"] == [True, False]
    assert out["wrong"] == ["divide has no input Z21033K2", "divide is not given its input \u201cy\u201d"]


def test_the_block_view_loads_only_its_own_files(tmp_path, monkeypatch):
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "blocks.js").write_text("//")
    (tmp_path / "secret.js").write_text("//")
    monkeypatch.setenv("WF_ZBLOCKS", str(tmp_path))
    assert review.script("/zblocks/js/blocks.js")[0] == tmp_path / "js" / "blocks.js"
    assert review.script("/review_blocks.js")[0].name == "review_blocks.js"
    for path in ("/zblocks/js/../secret.js", "/zblocks/secret.js", "/zblocks/js/none.js", "/review.py", "/p/i18n/en.json"):
        assert review.script(path) is None


@pytest.mark.skipif(not shutil.which("ruby"), reason="needs ruby")
def test_a_decimal_is_written_as_the_wiki_writes_it():
    import zobject_specs
    spec = lambda *values: {"function_zid": "{F}", "label": "x", "composition": {
        "list": [{"literal": v, "type": "Z20838"} for v in values], "type": "Z20838"}}
    # exponent and fraction of 2, 12, the square root of 2 and 1/2 as Z25232 and its testers hold them on the wiki
    held = {"2": ("Z16660", "1", "0"), "12": ("Z16660", "3", "2251799813685248"),
            "1.4142135623730951": ("Z16661", "0", "1865452045155277"), "0.5": ("Z16662", "1", "0")}
    out = zobject_specs.emit(spec(*held, "-1200", "0"), {"task": "function", "label": "f", "inputs": [], "output_type": "Z20838"})
    got = out["Z2K2"]["Z14K2"][1:]
    for (sign, size, fraction), n in zip(held.values(), got):
        assert n["Z20838K2"] == {"Z1K1": "Z16683", "Z16683K1": {"Z1K1": "Z16659", "Z16659K1": sign},
                                 "Z16683K2": {"Z1K1": "Z13518", "Z13518K1": size}}
        assert n["Z20838K1"]["Z16659K1"] == "Z16660" and n["Z20838K3"]["Z13518K1"] == fraction
        assert n["Z20838K4"] == {"Z1K1": "Z20825", "Z20825K1": "Z20837"}
    assert got[4]["Z20838K1"]["Z16659K1"] == "Z16662" and got[5]["Z20838K4"]["Z20825K1"] == "Z20829"
    import composition_run
    assert got == [composition_run.build_call({"literal": v, "type": "Z20838"}, {}) for v in (*held, "-1200", "0")]
    with pytest.raises(ValueError, match="finite number"):
        zobject_specs.emit(spec("abc"), {"task": "function", "label": "f", "inputs": [], "output_type": "Z20838"})
