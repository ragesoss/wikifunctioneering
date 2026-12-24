"""The review page: everything a post would send is on it, and it can do nothing but show."""
import http.client
import json
import threading
from html import escape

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
