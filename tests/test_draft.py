"""One short definition becomes the specs and the proposal, and what does not fit is refused before it is written."""
import json
import re

import pytest

import draft
import zobject_specs

F = "Z20838"


def function(label, output, *types):
    return {"label": label, "output": output, "args": [{"key": "", "label": f"in {i}", "type": t} for i, t in enumerate(types, 1)]}


KNOWN = {"Z21032": function("multiply", F, F, F), "Z21033": function("divide", F, F, F), "Z21004": function("log2", F, F),
         "Z26315": function("round", "Z16683", F), "Z33603": function("reference", F, "Z6001")}
for zid, f in KNOWN.items():
    f["args"] = [{**a, "key": f"{zid}K{i}"} for i, a in enumerate(f["args"], 1)]


def example():
    text = draft.__doc__
    start = text.index('{"slug"')
    return json.loads(text[start:text.index("A composition is calls")])


def test_the_example_in_its_own_help_is_drafted_whole(ws):
    names = draft.write(example(), KNOWN)
    held = json.loads((ws / "proposals/interval-in-cents.json").read_text())
    assert [o["placeholder_id"] for o in held["ops"]] == ["NEW_RATIO_FN", "NEW_RATIO_COMP", "NEW_RATIO_T1", "NEW_INTERVAL_FN",
                                                         "NEW_INTERVAL_COMP", "NEW_INTERVAL_T1"] and len(names) == 6
    specs = {o["placeholder_id"]: json.loads((ws / o["spec"]).read_text()) for o in held["ops"]}
    call = zobject_specs.emit(specs["NEW_INTERVAL_COMP"], specs["NEW_INTERVAL_FN"])["Z2K2"]["Z14K2"]
    assert call["Z7K1"] == "{NEW_RATIO_FN}" and call["{NEW_RATIO_FN}K1"]["Z21033K1"]["Z18K1"].endswith("K2")
    check = zobject_specs.emit(specs["NEW_RATIO_T1"], specs["NEW_RATIO_FN"])["Z2K2"]
    assert check["Z20K3"]["Z7K1"] == "Z31090" and check["Z20K3"]["Z31090K2"]["Z1K1"] == F


def test_a_value_is_written_as_its_place_takes_it():
    tree = draft.parse("Z33603(Q2610210)", {}, KNOWN, F)
    assert tree["args"]["Z33603K1"]["call"] == "Z6821"  # a whole item is fetched
    assert draft.value("-7", "Z16683") == {"literal": "-7", "type": "Z16683"}
    assert draft.value("true", "Z40")["literal"] == "Z41"


@pytest.mark.parametrize("composition, says", [
    ("Z21033(<a>)", "takes 2"), ("Z21033(<a>, 2, 3)", "takes 2"), ("Z21033(<b>, 2)", "no input <b>"),
    ("Z21033(Z26315(<a>), 2)", "gives"), ("Z21033(<a>, Q42)", "not a"), ("Z99(<a>)", "not a function"),
    ("Z21033(<a>, 2", "too soon"), ("Z21004(<a>) 3", "left over"), ("{SELF}(<a>)", "not a function")])
def test_what_does_not_fit_is_refused(composition, says):
    with pytest.raises(ValueError, match=re.escape(says)):
        draft.parse(composition, {"a": F}, KNOWN, F)


def test_a_posted_proposal_is_never_written_over(ws):
    draft.write(example(), KNOWN)
    with pytest.raises(ValueError, match="--replace"):
        draft.write(example(), KNOWN)
    draft.write(example(), KNOWN, replace=True)
    path = ws / "proposals/interval-in-cents.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "status": "posted"}))
    with pytest.raises(ValueError, match="posted"):
        draft.write(example(), KNOWN, replace=True)
