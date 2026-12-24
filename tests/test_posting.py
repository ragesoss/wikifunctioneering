"""What stands between a proposal and a live wiki. Fake sessions only: nothing here reaches the network."""
import json
import re
import subprocess
from pathlib import Path

import pytest

import posting
import wd_apply
import workspace

ITEM = {"slug": "tune", "rationale": "why", "ops": [
    {"op": "create_item", "placeholder_id": "NEW_T", "labels": {"en": "A tune"}, "claims": []},
    {"op": "add_claim", "entity": "{NEW_T}", "property": "P31", "value": "Q170412"},
    {"op": "add_claim", "entity": "{NEW_T}", "property": "P136", "value": "Q213714"}]}


class Wiki:
    """Answers writes in turn; an exception in `answers` is a connection that dropped."""
    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def _write(self, params, post):
        self.sent.append(params)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


MADE = {"entity": {"id": "Q900"}}


def claim(n):
    return {"claim": {"id": f"Q900$c{n}"}}


@pytest.fixture
def run(ws, monkeypatch, capsys):
    monkeypatch.setattr(wd_apply, "INTER_EDIT_SLEEP", 0)
    for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID"):  # the tests may themselves be run from Codex
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(wd_apply, "claim_exists", lambda *a, **k: False)
    monkeypatch.setattr("wd_common.wbgetentities", lambda *a, **k: {})

    def go(*args, wiki=None):
        monkeypatch.setattr(wd_apply, "wikidata_session", lambda: wiki or pytest.fail("logged in"))
        monkeypatch.setattr("sys.argv", ["wd_apply.py", *args])
        try:
            rc = wd_apply.main()
        except ConnectionError:
            rc = "dropped"
        out = capsys.readouterr()
        return rc, out.out + out.err
    return go


def write(ws, proposal):
    path = ws / "proposals" / f"{proposal['slug']}.json"
    path.write_text(json.dumps(proposal))
    return path


def code_of(run, slug="tune"):
    return re.search(r"Review code: (\w+)", run("--slug", slug)[1]).group(1)


def test_a_post_needs_the_code_of_what_was_read(ws, run):
    path = write(ws, ITEM)
    code = code_of(run)
    assert run("--slug", "tune", "--apply")[0] == 2
    with pytest.raises(SystemExit):  # the ask rule is on the whole word
        run("--slug", "tune", "--app", "--reviewed", code)
    changed = json.loads(json.dumps(ITEM))
    changed["ops"][1]["value"] = "Q1"
    write(ws, changed)
    rc, text = run("--slug", "tune", "--apply", "--reviewed", code)
    assert rc == 2 and "changed since it was read" in text
    assert "posting" not in json.loads(path.read_text())


def test_a_post_is_made_once(ws, run):
    path = write(ws, ITEM)
    code = code_of(run)
    wiki = Wiki(MADE, claim(1), claim(2))
    assert run("--slug", "tune", "--apply", "--reviewed", code, wiki=wiki)[0] == 0
    done = json.loads(path.read_text())
    assert done["status"] == "posted" and "posting" not in done and done["posted"]["reviewed"] == code
    assert done["posted"]["placeholder_env"] == {"NEW_T": "Q900"}
    assert [p.get("entity") for p in wiki.sent] == [None, "Q900", "Q900"]
    for extra in ((), ("--resume",)):
        rc, text = run("--slug", "tune", "--apply", "--reviewed", code, *extra)
        assert rc == 2 and "already posted" in text


def test_a_refused_edit_is_resumed_without_a_second_item(ws, run):
    path = write(ws, ITEM)
    code = code_of(run)
    rc, text = run("--slug", "tune", "--apply", "--reviewed", code, wiki=Wiki(MADE, {"error": {"code": "readonly"}}))
    assert rc == 1 and "--resume" in text
    assert workspace.state(json.loads(path.read_text())) == "partial"
    assert run("--slug", "tune", "--apply", "--reviewed", code)[0] == 2  # not without saying so
    wiki = Wiki(claim(1), claim(2))
    assert run("--slug", "tune", "--apply", "--reviewed", code, "--resume", wiki=wiki)[0] == 0
    assert [p["action"] for p in wiki.sent] == ["wbcreateclaim", "wbcreateclaim"]
    assert len(json.loads(path.read_text())["posted"]["ops"]) == 3


def test_an_unanswered_edit_waits_for_the_persons_word(ws, run):
    write(ws, ITEM)
    code = code_of(run)
    post = ("--slug", "tune", "--apply", "--reviewed", code)
    assert run(*post, wiki=Wiki(ConnectionError()))[0] == "dropped"
    rc, text = run(*post, "--resume")
    assert rc == 2 and "may be live" in text
    assert run(*post, "--resume", "--unanswered", "landed")[0] == 2  # it made an item: which?
    wiki = Wiki(claim(1), claim(2))
    assert run(*post, "--resume", "--unanswered", "landed:Q900", wiki=wiki)[0] == 0
    assert {p["entity"] for p in wiki.sent} == {"Q900"}


def test_a_lost_edit_is_sent_again(ws, run):
    write(ws, ITEM)
    code = code_of(run)
    post = ("--slug", "tune", "--apply", "--reviewed", code)
    run(*post, wiki=Wiki(ConnectionError()))
    assert run(*post, "--resume", "--unanswered", "lost", wiki=Wiki(MADE, claim(1), claim(2)))[0] == 0


def test_a_wiki_too_busy_is_a_known_no(ws, run, monkeypatch):
    path = write(ws, ITEM)
    code = code_of(run)
    monkeypatch.setattr(wd_apply, "MAXLAG_MAX_RETRIES", 1)
    monkeypatch.setattr(wd_apply.time, "sleep", lambda s: None)
    assert run("--slug", "tune", "--apply", "--reviewed", code, wiki=Wiki({"error": {"code": "maxlag"}}))[0] == 1
    assert json.loads(path.read_text())["posting"]["ops"]["1"]["state"] == "failed"


def test_a_bad_last_op_is_found_before_the_first_is_sent(ws, run):
    bad = json.loads(json.dumps(ITEM))
    bad["ops"][2]["entity"] = "{NEW_TYPO}"
    write(ws, bad)
    rc, text = run("--slug", "tune")
    assert rc == 2 and "op 3" in text and "NEW_TYPO" in text


def test_summaries_claim_only_the_purpose_given(ws):
    item, sense = {"op": "create_item", "labels": {"en": "x"}}, {"op": "add_sense", "lexeme": "L1", "glosses": {}}
    for made in (wd_apply.summary_create_item(ITEM, item), wd_apply.summary_add_sense(ITEM, sense)):
        assert "Z33668" not in made and "lookups" not in made and wd_apply.AI_DISCLOSURE in made
    assert "for a reason" in wd_apply.summary_create_item(ITEM, {**item, "purpose": "for a reason"})


FUNC = {"task": "function", "label": "partial", "description": "d", "output_type": "Z20838",
        "inputs": [{"label": "fundamental", "type": "Z20838"}, {"label": "number", "type": "Z16683"}]}
COMP = {"function_zid": "{NEW_FN}", "label": "by multiplying", "composition": {
    "call": "Z21032", "name": "multiply", "args": {"Z21032K1": {"ref": "fundamental"}, "Z21032K2": {"ref": "number"}}}}
TEST = {"function_zid": "{NEW_FN}", "label": "third", "test_call": {
    "call": "{NEW_FN}", "args": {"{NEW_FN}K2": {"literal": "3", "type": "Z16683"}}}}


def function_proposal(ws, comp=COMP):
    for name, spec in (("f.func", FUNC), ("f.comp", comp), ("f_3.tester", TEST)):
        (ws / "zobjects" / f"{name}.json").write_text(json.dumps(spec))
    return write(ws, {"slug": "fn", "ops": [
        {"op": "create_zobject", "placeholder_id": "NEW_FN", "spec": "zobjects/f.func.json"},
        {"op": "create_zobject", "spec": "zobjects/f.comp.json"},
        {"op": "create_zobject", "spec": "zobjects/f_3.tester.json"}]})


def test_a_function_goes_up_with_its_composition_and_tests(ws, run, monkeypatch):
    path = function_proposal(ws)
    text = run("--slug", "fn")[1]
    assert "input:        fundamental (Z20838)" in text and "Z21032K1: the input \u201cfundamental\u201d" in text
    code, made = re.search(r"Review code: (\w+)", text).group(1), []

    class WF:
        def create(self, obj, summary):
            made.append((json.loads(obj)["Z2K2"], summary))
            return {"wikilambda_edit": {"title": f"Z{500 + len(made)}"}}
    monkeypatch.setattr(wd_apply, "wikifunctions_session", WF)
    assert run("--slug", "fn", "--apply", "--reviewed", code)[0] == 0
    shell, comp, tester = (m[0] for m in made)
    assert shell["Z1K1"] == "Z8" and comp["Z14K1"] == tester["Z20K1"] == "Z501"
    assert comp["Z14K2"]["Z21032K1"] == {"Z1K1": "Z18", "Z18K1": "Z501K1"} and "Z501K2" in tester["Z20K2"]
    assert json.loads(path.read_text())["posted"]["placeholder_env"] == {"NEW_FN": "Z501"}


def test_a_spec_is_part_of_what_was_read(ws, run):
    function_proposal(ws)
    code = code_of(run, "fn")
    function_proposal(ws, comp={**COMP, "label": "another"})
    assert run("--slug", "fn", "--apply", "--reviewed", code)[0] == 2


def test_an_unknown_input_is_found_in_review(ws, run):
    function_proposal(ws, comp={**COMP, "composition": {"ref": "no such input"}})
    rc, text = run("--slug", "fn")
    assert rc == 2 and "no such input" in text


def test_the_workspace_is_its_own_repository(ws):
    top = subprocess.run(["git", "-C", str(ws), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    assert top.stdout.strip() == str(ws)
    (ws / "README.md").write_text("mine")
    workspace.init()
    assert (ws / "README.md").read_text() == "mine"
    assert not subprocess.run(["git", "-C", str(ws), "remote"], capture_output=True, text=True).stdout


def test_followup_tells_a_standing_edit_from_a_lost_one():
    import wd_followup as F
    ents = {"Q1": {"id": "Q1", "claims": {"P31": [{"id": "Q1$a", "qualifiers": {"P3831": [
        {"datavalue": {"value": {"id": "Q5"}}}]}, "references": [{"hash": "h"}]}]}},
        "L2": {"id": "L2", "senses": [{"id": "L2-S1", "claims": {"P9970": [{"id": "L2-S1$b"}]}}]},
        "Q3": {"id": "Q4"}, "Q9": {"id": "Q9", "missing": ""}}
    say = lambda **r: F.verdict(r, ents, {"Z7"})  # noqa: E731
    assert say(op="add_claim", entity="Q1", claim_id="Q1$a") == F.THERE
    assert say(op="add_claim", entity="Q1", claim_id="Q1$zz") == F.GONE
    assert say(op="add_claim", entity="L2-S1", claim_id="L2-S1$b") == F.THERE
    assert say(op="add_sense", result_sense_id="L2-S4") == F.GONE
    assert say(op="create_item", result_qid="Q3") == F.GONE and say(op="create_item", result_qid="Q9") == F.GONE
    assert say(op="add_qualifier", entity="Q1", claim="Q1$a", property="P3831", value="Q5") == F.THERE
    assert say(op="add_qualifier", entity="Q1", claim="Q1$a", property="P3831", value="Q6") == F.GONE
    assert say(op="add_reference", entity="Q1", claim="Q1$a", reference_hash="x") == F.GONE
    assert say(op="create_zobject", result_zid="Z7") == F.THERE and say(op="create_zobject", result_zid="Z8") == F.GONE


def test_a_settled_loss_is_counted_and_not_reported(monkeypatch):
    import wd_followup as F
    monkeypatch.setattr(F, "wbgetentities", lambda *a, **k: {"Q1": {"id": "Q1", "claims": {}}})
    lost = {"posted": {"ops": [{"op": "add_claim", "entity": "Q1", "property": "P31", "value": "Q2", "claim_id": "Q1$a"}]}}
    rows = F.read_back({"new": lost, "old": {**lost, "settled": "undone; redone as old-v2"}})
    assert {r["slug"]: r["state"] for r in rows} == {"new": F.GONE, "old": F.SETTLED}


def test_an_alias_is_shown_sent_once_and_read_back(ws, run, monkeypatch):
    import wd_followup
    live = {"id": "Q5", "labels": {"en": {"value": "The Teetotaller's"}}, "aliases": {}, "claims": {}}
    monkeypatch.setattr("wd_common.wbgetentities", lambda ids, **k: {"Q5": live})
    path = write(ws, {"slug": "tune", "ops": [{"op": "add_alias", "entity": "Q5", "value": "Temperance | Reel"}]})
    text = run("--slug", "tune")[1]
    assert "also known as (en): Temperance | Reel" in text and "Not postable" not in text
    wiki = Wiki({"success": 1})
    assert run("--slug", "tune", "--apply", "--reviewed", code_of(run), wiki=wiki)[0] == 0
    assert wiki.sent[0]["action"] == "wbsetaliases" and wiki.sent[0]["id"] == "Q5"
    result = json.loads(path.read_text())["posted"]["ops"][0]
    assert wd_followup.verdict(result, {"Q5": live}, set()) == wd_followup.GONE
    live["aliases"] = {"en": [{"value": "Temperance | Reel"}]}
    assert wd_followup.verdict(result, {"Q5": live}, set()) == wd_followup.THERE
    write(ws, {"slug": "tune", "ops": [{"op": "add_alias", "entity": "Q5", "value": "The Teetotaller's"}]})
    text = run("--slug", "tune")[1]
    assert "Not postable" in text and "already has" in text
    wiki = Wiki()
    assert run("--slug", "tune", "--apply", "--reviewed", code_of(run), wiki=wiki)[0] == 1 and not wiki.sent


def test_nothing_is_written_from_a_codex_shell(ws, run, monkeypatch, tmp_path):
    write(ws, ITEM)
    code = code_of(run)
    monkeypatch.setenv("CODEX_THREAD_ID", "t")
    assert run("--slug", "tune")[0] == 0  # showing is the lane's
    rc, text = run("--slug", "tune", "--apply", "--reviewed", code)
    assert rc == 2 and "own terminal" in text
    (tmp_path / "z.json").write_text("{}")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    for cmd in (["python3", "wikifunctions_edit.py", "create", "--file", str(tmp_path / "z.json")], ["ruby", "wf.rb", "x"]):
        r = subprocess.run(cmd, cwd=scripts, capture_output=True, text=True)
        assert r.returncode and "own terminal" in r.stderr, cmd


def test_claude_code_asks_before_every_writing_script():
    """The rules as Claude Code matches them: `*` is any run of characters, the whole command compared."""
    from fnmatch import fnmatchcase
    root = Path(__file__).resolve().parents[1]
    rules = [r[len("Bash("):-1] for r in json.loads((root / ".claude/settings.json").read_text())["permissions"]["ask"]]
    asks = lambda cmd: any(fnmatchcase(cmd, r) for r in rules)  # noqa: E731
    for cmd in ("python3 scripts/wd_apply.py --slug x --apply --reviewed abc", "python /a/b/scripts/wd_apply.py --apply",
                "python3 scripts/wikifunctions_edit.py create --summary x", "python scripts/wikifunctions_edit.py update Z1",
                "ruby scripts/wf.rb zobjects/x.comp.json"):
        assert asks(cmd), cmd
    for cmd in ("python3 scripts/wd_apply.py --slug x", "python3 scripts/wd_followup.py", "cat scripts/wf.rb"):
        assert not asks(cmd), cmd
