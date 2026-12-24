#!/usr/bin/env python3
"""Apply approved proposal edits to Wikidata and Wikifunctions.

Reads a proposal file from the workspace (scripts/workspace.py) and executes
its `ops`. By default nothing is posted: it prints a semantic diff of the
changes (entity-level, labels resolved) and a review code. Posting needs that
code, and is refused if anything shown has changed since (scripts/posting.py).

Status lifecycle in the proposal file:
  draft \u2192 (partial, while a post is under way or stopped) \u2192 posted

Supported op kinds:
  - create_item   wbeditentity new=item with labels/descriptions/aliases/claims
  - add_sense     wbladdsense on an existing lexeme (gloss-only; claims via add_claim)
  - add_claim     wbcreateclaim on any entity (Q, L, or L-Sn for senses);
                  wbsetclaim when the new statement carries qualifiers/references
  - add_qualifier wbsetqualifier on an existing statement (by GUID); the
                  value may be a {PLACEHOLDER} from an earlier op
  - add_reference wbsetreference on an existing statement (by GUID)
  - add_alias     wbsetaliases: one more name for an existing entity
  - create_zobject  a new Wikifunctions function, composition or tester from
                  its spec file (scripts/zobject_specs.py)

Rate limiting: every Wikidata write includes maxlag=5; we sleep 2 s between
edits and retry with exponential backoff on maxlag errors (16 attempts).

Usage:
    python3 scripts/wd_apply.py --slug cancel-ui-concept                # show it, with its review code
    python3 scripts/wd_apply.py --slug cancel-ui-concept --show-payload # and the raw API payloads
    python3 scripts/wd_apply.py --slug cancel-ui-concept --apply --reviewed CODE            # post
    python3 scripts/wd_apply.py --slug cancel-ui-concept --apply --reviewed CODE --resume   # take up a stopped post
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import uuid
from pathlib import Path

import posting
import workspace
import zobject_specs

# Disclosure string comes from .env's AI_DISCLOSURE template with {model}
# filled from CLAUDE_MODEL / AI_MODEL (see scripts/config.py) — never
# hardcode a model version here.
from config import AI_DISCLOSURE  # noqa: E402
INTER_EDIT_SLEEP = 2.0
MAXLAG = "5"               # overridable with --maxlag
MAXLAG_MAX_RETRIES = 16
MAXLAG_RETRY_WAIT = 12.0   # seconds; doubles each retry...
MAXLAG_RETRY_WAIT_CAP = 60.0  # ...up to this, so ~15 min of patience in all

_PLACEHOLDER_RE = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


# ------------------------- Summaries --------------------------------
# Kept short and specific \u2014 Wikidata summaries are shown in watchlists
# and recent changes. Describe WHAT and WHY; cite the proposal slug.

def summary_create_item(proposal: dict, op: dict) -> str:
    slug = proposal.get("slug", "?")
    label = op.get("labels", {}).get("en", "?")
    claims = op.get("claims", [])
    claims_str = ", ".join(f"{c['property']}={c['value']}" for c in claims)
    purpose = f" {op['purpose']}" if op.get("purpose") else ""
    return (
        f"Create \u201c{label}\u201d ({claims_str}){purpose}. "
        f"Proposal: {slug}. {AI_DISCLOSURE}"
    )


def summary_add_qualifier(proposal: dict, op: dict) -> str:
    slug = proposal.get("slug", "?")
    return (
        f"Add qualifier {op['property']}={op['value']} to {op['entity']} "
        f"{op.get('statement_property', '?')}={op.get('statement_value', '?')}. "
        f"Proposal: {slug}. {AI_DISCLOSURE}"
    )


def summary_add_claim(proposal: dict, op: dict, resolved_value: str,
                      resolved_entity: str | None = None) -> str:
    slug = proposal.get("slug", "?")
    entity = resolved_entity or op["entity"]
    return (
        f"Add {op['property']}={resolved_value} on {entity}. "
        f"Proposal: {slug}. {AI_DISCLOSURE}"
    )


def summary_add_reference(proposal: dict, op: dict) -> str:
    props = ", ".join(sp["property"] for sp in op["reference"])
    return (f"Add reference ({props}) to {op['entity']} "
            f"{op.get('statement_property', '?')}={op.get('statement_value', '?')}. "
            f"Proposal: {proposal.get('slug', '?')}. {AI_DISCLOSURE}")


def summary_add_sense(proposal: dict, op: dict) -> str:
    slug = proposal.get("slug", "?")
    gloss = op.get("glosses", {}).get("en", "?")
    purpose = f" {op['purpose']}" if op.get("purpose") else ""
    return (
        f"Add sense \u201c{gloss}\u201d to {op['lexeme']}{purpose}. "
        f"Proposal: {slug}. {AI_DISCLOSURE}"
    )


def summary_create_zobject(proposal: dict, op: dict, spec: dict) -> str:
    what = op.get("summary") or f"New {zobject_specs.kind(spec)}: {spec.get('label', '?')}"
    return f"{what}. Proposal: {proposal.get('slug', '?')}. {AI_DISCLOSURE}"


def summary_update_description(proposal: dict, op: dict) -> str:
    slug = proposal.get("slug", "?")
    return (f"Update {op.get('lang', 'en')} description on {op['entity']}. "
            f"Proposal: {slug}. {AI_DISCLOSURE}")


def summary_add_alias(proposal: dict, op: dict) -> str:
    slug = proposal.get("slug", "?")
    return (f"Add {op.get('lang', 'en')} alias \u201c{op['value']}\u201d on {op['entity']}. "
            f"Proposal: {slug}. {AI_DISCLOSURE}")


# ------------------------- Request builders -------------------------

def _entity_value(qid: str) -> dict:
    return {"entity-type": "item", "numeric-id": int(qid[1:]), "id": qid}


def build_create_item(op: dict, summary: str) -> dict:
    data: dict = {"labels": {}, "descriptions": {}, "aliases": {}, "claims": {}}
    for lg, v in (op.get("labels") or {}).items():
        data["labels"][lg] = {"language": lg, "value": v}
    for lg, v in (op.get("descriptions") or {}).items():
        data["descriptions"][lg] = {"language": lg, "value": v}
    for lg, vs in (op.get("aliases") or {}).items():
        data["aliases"][lg] = [{"language": lg, "value": v} for v in vs]
    for cl in op.get("claims") or []:
        data["claims"].setdefault(cl["property"], []).append(_statement(cl, cl["value"]))
    # Drop empty sub-dicts so we don't send noise.
    data = {k: v for k, v in data.items() if v}
    return {
        "params": {"action": "wbeditentity", "new": "item",
                   "summary": summary, "bot": "0",
                   "format": "json", "maxlag": "5"},
        "post": {"data": json.dumps(data, ensure_ascii=False)},
    }


_PRECISION = {"century": 7, "decade": 8, "year": 9, "month": 10, "day": 11}


def _time_value(value: str, precision) -> dict:
    """value: "1935", "1935-12", "1935-12-06", or a full "+1935-00-00T00:00:00Z";
    precision: year / month / day (or the Wikibase integer). Gregorian."""
    if not value.startswith(("+", "-")):
        parts = (value.split("-") + ["00", "00"])[:3]
        value = f"+{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}T00:00:00Z"
    if isinstance(precision, str):
        precision = _PRECISION[precision]
    return {"time": value, "timezone": 0, "before": 0, "after": 0,
            "precision": precision,
            "calendarmodel": "http://www.wikidata.org/entity/Q1985727"}


def _raw_value(value: str, value_type: str = "item", language: str | None = None,
               precision=None):
    """The `value` part of a datavalue.
    value_type: "item" (Q-ID), "string" (string / external-id / url),
    "monolingualtext" (needs `language`), "time" (takes `precision`,
    default "day")."""
    if value_type == "string":
        return value
    if value_type == "monolingualtext":
        return {"text": value, "language": language or "en"}
    if value_type == "time":
        return _time_value(value, precision or "day")
    return _entity_value(value)


_DV_TYPE = {"item": "wikibase-entityid", "string": "string",
            "monolingualtext": "monolingualtext", "time": "time"}


def _snak(spec: dict) -> dict:
    """spec: {"property", "value", optional "value_type", "language", "precision"}."""
    vt = spec.get("value_type", "item")
    return {"snaktype": "value", "property": spec["property"],
            "datavalue": {"value": _raw_value(spec["value"], vt, spec.get("language"),
                                              spec.get("precision")),
                          "type": _DV_TYPE[vt]}}


def _snak_map(specs: list[dict]) -> dict:
    out: dict[str, list] = {}
    for sp in specs:
        out.setdefault(sp["property"], []).append(_snak(sp))
    return out


def _value_matches(api_value, value: str, value_type: str = "item", precision=None) -> bool:
    """Does a datavalue `value` read back from the API equal this spec value?"""
    if value_type == "string":
        return api_value == value
    if value_type == "monolingualtext":
        return (api_value or {}).get("text") == value
    if value_type == "time":
        want = _time_value(value, precision or "day")
        return ((api_value or {}).get("time") == want["time"]
                and api_value.get("precision") == want["precision"])
    return (api_value or {}).get("id") == value


def _statement(spec: dict, value: str) -> dict:
    """Statement JSON for a claim spec ({"property", "value", optional
    "value_type"/"language"/"precision", "qualifiers": [snak specs],
    "references": [[snak specs], ...]}), with `value` already resolved."""
    st = {"type": "statement", "rank": "normal",
          "mainsnak": _snak({**spec, "value": value})}
    if spec.get("qualifiers"):
        st["qualifiers"] = _snak_map(spec["qualifiers"])
    if spec.get("references"):
        st["references"] = [{"snaks": _snak_map(block)} for block in spec["references"]]
    return st


def build_add_claim(entity: str, op: dict, value: str, summary: str) -> dict:
    """wbcreateclaim for a bare statement; wbsetclaim (one edit) when the
    op also carries `qualifiers` and/or `references` (lists of snak specs;
    `references` is a list of reference blocks, each a list of snak specs)."""
    vt = op.get("value_type", "item")
    if op.get("qualifiers") or op.get("references"):
        claim = {"id": f"{entity}${uuid.uuid4()}", **_statement(op, value)}
        return {
            "params": {"action": "wbsetclaim", "summary": summary, "bot": "0",
                       "format": "json", "maxlag": "5"},
            "post": {"claim": json.dumps(claim, ensure_ascii=False)},
        }
    return {
        "params": {"action": "wbcreateclaim", "entity": entity,
                   "property": op["property"], "snaktype": "value",
                   "summary": summary, "bot": "0",
                   "format": "json", "maxlag": "5"},
        "post": {"value": json.dumps(_raw_value(value, vt, op.get("language"),
                                                op.get("precision")),
                                     ensure_ascii=False)},
    }


def build_add_reference(claim_guid: str, block: list[dict], summary: str) -> dict:
    return {
        "params": {"action": "wbsetreference", "statement": claim_guid,
                   "summary": summary, "bot": "0", "format": "json", "maxlag": "5"},
        "post": {"snaks": json.dumps(_snak_map(block), ensure_ascii=False)},
    }


def build_add_qualifier(claim_guid: str, op: dict, value: str, summary: str) -> dict:
    """wbsetqualifier: add a qualifier to an existing statement, addressed by
    its GUID (e.g. Q12416644$dbf00af7-...). The qualifier value follows the
    op's `value_type` (default item) with `value` already resolved."""
    return {
        "params": {"action": "wbsetqualifier", "claim": claim_guid,
                   "property": op["property"], "snaktype": "value",
                   "summary": summary, "bot": "0",
                   "format": "json", "maxlag": "5"},
        "post": {"value": json.dumps(_raw_value(value, op.get("value_type", "item"),
                                                op.get("language"), op.get("precision")),
                                     ensure_ascii=False)},
    }


def build_add_alias(op: dict, summary: str) -> dict:
    """One alias, added to those there. The leading \\x1f makes the API split on it and not on a `|` in the name."""
    return {
        "params": {"action": "wbsetaliases", "id": op["entity"], "language": op.get("lang", "en"),
                   "summary": summary, "bot": "0", "format": "json", "maxlag": "5"},
        "post": {"add": "\x1f" + op["value"]},
    }


def check_alias(op: dict) -> str | None:
    """Why this alias must not be sent, else None: the entity is gone, or has the name already."""
    from wd_common import wbgetentities
    entity = wbgetentities([op["entity"]], props="labels|aliases").get(op["entity"])
    if not entity or "missing" in entity or entity.get("id", op["entity"]) != op["entity"]:
        return f"{op['entity']} is not there, or was merged"
    lang = op.get("lang", "en")
    names = [entity.get("labels", {}).get(lang, {}).get("value"),
             *(a["value"] for a in entity.get("aliases", {}).get(lang, []))]
    return f"{op['entity']} already has the {lang} name {op['value']!r}" if op["value"] in names else None


def claim_exists(entity: str, pid: str, value: str, value_type: str,
                 precision=None) -> bool:
    """True if `entity` already has a `pid` statement with this main value,
    so reruns after a partial apply don't create duplicate statements."""
    from wd_common import wbgetentities
    claims = wbgetentities([entity], props="claims").get(entity, {}).get("claims", {})
    return any(_value_matches(c["mainsnak"].get("datavalue", {}).get("value"),
                              value, value_type, precision)
               for c in claims.get(pid, []))


def check_qualifier_target(op: dict, check_qualifier: bool = True,
                           value: str | None = None) -> str | None:
    """Re-read the statement behind `op['claim']` and confirm it is the one
    the proposal thinks it is (right property and main value) and, when
    `check_qualifier`, does not already carry the qualifier `value` (the
    op's value with placeholders resolved). Returns None when fine, else a
    message. Also used as the add_reference pre-check. A statement whose
    main value isn't an item is matched with `statement_value_type` (and
    `statement_precision` for times)."""
    import urllib.parse
    from wd_common import _http_get_json
    from config import WIKIDATA_API
    params = {"action": "wbgetclaims", "claim": op["claim"], "format": "json"}
    data = _http_get_json(f"{WIKIDATA_API}?{urllib.parse.urlencode(params)}")
    claims = [c for cs in data.get("claims", {}).values() for c in cs]
    if not claims:
        return f"statement {op['claim']} not found"
    c = claims[0]
    prop = c["mainsnak"].get("property")
    val = c["mainsnak"].get("datavalue", {}).get("value")
    if op.get("statement_property") and prop != op["statement_property"]:
        return f"statement is {prop}, expected {op['statement_property']}"
    if op.get("statement_value") and not _value_matches(
            val, op["statement_value"], op.get("statement_value_type", "item"),
            op.get("statement_precision")):
        return f"statement value is {json.dumps(val)}, expected {op['statement_value']}"
    value = op.get("value") if value is None else value
    if not check_qualifier or _PLACEHOLDER_RE.search(value):
        return None  # an unresolved placeholder (dry run) can't be present yet
    for q in c.get("qualifiers", {}).get(op["property"], []):
        if _value_matches(q.get("datavalue", {}).get("value"), value,
                          op.get("value_type", "item"), op.get("precision")):
            return f"qualifier {op['property']}={value} already present"
    return None


def build_add_sense(lexeme_id: str, glosses: dict, summary: str) -> dict:
    """wbladdsense POST to append a new sense to an existing lexeme.
    Claims on the new sense are added via follow-up wbcreateclaim ops
    (the lemma-sense data model doesn't bundle them in this API)."""
    data = {"glosses": {lg: {"language": lg, "value": v}
                         for lg, v in glosses.items()}}
    return {
        "params": {"action": "wbladdsense", "lexemeId": lexeme_id,
                   "summary": summary, "bot": "0",
                   "format": "json", "maxlag": "5"},
        "post": {"data": json.dumps(data, ensure_ascii=False)},
    }


# ------------------------- Placeholder resolution -------------------

def resolve_placeholders(value: str, env: dict[str, str]) -> str:
    def _sub(m):
        name = m.group(1)
        if name not in env:
            raise KeyError(f"Placeholder {{{name}}} is not yet resolved")
        return env[name]
    return _PLACEHOLDER_RE.sub(_sub, value)


class GaveUp(RuntimeError):
    """The wiki kept answering that it was too busy: the edit is known not to have landed."""


def post_with_maxlag_retry(session, params: dict, post: dict) -> dict:
    """POST a write, retrying with exponential backoff on maxlag errors.
    maxlag is Wikidata's standard backpressure signal \u2014 when the cluster is
    behind, polite clients wait and retry rather than hammering."""
    wait = MAXLAG_RETRY_WAIT
    params = {**params, "maxlag": MAXLAG}
    for attempt in range(1, MAXLAG_MAX_RETRIES + 1):
        r = session._write(params, post)
        err = r.get("error")
        if err and err.get("code") == "maxlag":
            lag = err.get("lag", "?")
            print(f"    (maxlag: {lag}s lagged; waiting {wait:.0f}s then retrying, "
                  f"attempt {attempt}/{MAXLAG_MAX_RETRIES})")
            time.sleep(wait)
            wait = min(wait * 2, MAXLAG_RETRY_WAIT_CAP)
            continue
        return r
    raise GaveUp(f"Gave up after {MAXLAG_MAX_RETRIES} maxlag retries; Wikidata cluster backed up. Try again later.")


# ------------------------- Dry-run printing -------------------------

# ------------------------- Semantic diff view ----------------------

def _gather_ref_ids(proposal: dict) -> set[str]:
    """Collect every Q/L/P id we'll want labels for in the semantic diff."""
    ids = {"P31", "P279", "P5137"}
    for op in proposal.get("ops") or []:
        if op["op"] == "create_item":
            for cl in op.get("claims", []):
                ids.add(cl["property"])
                v = cl["value"]
                if cl.get("value_type", "item") == "item" and v and v[0] in "QLP":
                    ids.add(v)
                for sp in cl.get("qualifiers", []) + [s for b in cl.get("references", []) for s in b]:
                    ids.add(sp["property"])
                    if sp.get("value_type", "item") == "item":
                        ids.add(sp["value"])
        elif op["op"] == "add_sense":
            ids.add(op["lexeme"])
        elif op["op"] == "add_claim":
            ids.add(op["property"])
            vals = [op["entity"]] if op.get("value_type") == "string" else [op["entity"], op["value"]]
            for v in vals:
                if not v or v.startswith("{"):
                    continue
                if v[0] in "QLP":
                    ids.add(v.split("-")[0] if "-S" in v else v)
            for sp in op.get("qualifiers", []) + [s for b in op.get("references", []) for s in b]:
                ids.add(sp["property"])
                if sp.get("value_type", "item") == "item":
                    ids.add(sp["value"])
        elif op["op"] == "add_alias":
            ids.add(op["entity"])
        elif op["op"] == "add_qualifier":
            for v in (op.get("entity"), op.get("statement_property"),
                      op.get("statement_value"), op["property"], op["value"]):
                if v and v[0] in "QLP":
                    ids.add(v)
        elif op["op"] == "add_reference":
            for v in (op.get("entity"), op.get("statement_property"), op.get("statement_value")):
                if v and v[0] in "QLP":
                    ids.add(v)
            for sp in op["reference"]:
                ids.add(sp["property"])
                if sp.get("value_type", "item") == "item":
                    ids.add(sp["value"])
    return ids


def _fmt_q_or_placeholder(val: str, ents: dict) -> str:
    if not val:
        return "?"
    if val.startswith("{"):
        return val
    if val[0] in "QLP":
        lbl = ents.get(val, {}).get("labels", {}).get("en", {}).get("value")
        if not lbl and val.startswith("L"):
            lemmas = ents.get(val, {}).get("lemmas", {})
            lbl = (lemmas.get("en") or next(iter(lemmas.values()), {}) or {}).get("value")
        return f"{val} \u201c{lbl or '?'}\u201d"
    return val


def _fmt_value(sp: dict, ents: dict) -> str:
    vt = sp.get("value_type", "item")
    if vt == "item":
        return _fmt_q_or_placeholder(sp["value"], ents)
    if vt == "time":
        return f"{sp['value']} (precision: {sp.get('precision', 'day')})"
    if vt == "monolingualtext":
        return f"\u201c{sp['value']}\u201d ({sp.get('language', 'en')})"
    return f"\u201c{sp['value']}\u201d"


def _fmt_snak(sp: dict, ents: dict) -> str:
    return f"{_fmt_q_or_placeholder(sp['property'], ents)} = {_fmt_value(sp, ents)}"


def render_semantic_diff(proposal: dict, ents: dict, specs: dict | None = None) -> list[str]:
    """Render the proposal's ops as entity-level changes, not API calls.
    Shows before/after for the Wikidata data model."""
    out: list[str] = []
    ops = proposal.get("ops") or []
    if not ops:
        return ["  (no ops)"]

    for i, op in enumerate(ops, 1):
        out.append("")
        if op["op"] == "create_item":
            ph = op.get("placeholder_id") or "NEW_Q"
            out.append(f"Change {i} \u2014 CREATE new Q-item ({{{ph}}})")
            for lg, v in (op.get("labels") or {}).items():
                out.append(f"  label ({lg}):         {v}")
            for lg, v in (op.get("descriptions") or {}).items():
                out.append(f"  description ({lg}):   {v}")
            for lg, vs in (op.get("aliases") or {}).items():
                out.append(f"  aliases ({lg}):       {', '.join(vs)}")
            for cl in op.get("claims", []):
                pid = _fmt_q_or_placeholder(cl["property"], ents)
                out.append(f"  {pid}  \u2192  {_fmt_value(cl, ents)}")
                for sp in cl.get("qualifiers", []):
                    out.append(f"      qualifier {_fmt_snak(sp, ents)}")
                for block in cl.get("references", []):
                    out.append(f"      reference: " + "; ".join(_fmt_snak(sp, ents) for sp in block))

        elif op["op"] == "add_sense":
            ph = op.get("placeholder_id") or "NEW_SENSE"
            lex_id = op["lexeme"]
            out.append(f"Change {i} \u2014 ADD new sense to {_fmt_q_or_placeholder(lex_id, ents)}")
            lex = ents.get(lex_id, {})
            existing = lex.get("senses", [])
            if existing:
                out.append(f"  existing senses (unchanged):")
                for s in existing:
                    gloss = s.get("glosses", {}).get("en", {}).get("value") or \
                            next(iter(s.get("glosses", {}).values()), {}).get("value", "?")
                    out.append(f"    {s['id']}  \u2014  \u201c{gloss}\u201d")
            out.append(f"  \u2192 NEW sense ({{{ph}}}):")
            for lg, v in (op.get("glosses") or {}).items():
                out.append(f"    gloss ({lg}): \u201c{v}\u201d")

        elif op["op"] == "add_claim":
            ent = op["entity"]
            pid = _fmt_q_or_placeholder(op["property"], ents)
            val = _fmt_value(op, ents)
            ent_r = _fmt_q_or_placeholder(ent, ents)
            out.append(f"Change {i} \u2014 ADD statement")
            out.append(f"  {ent_r}")
            out.append(f"    {pid}  \u2192  {val}")
            for sp in op.get("qualifiers", []):
                out.append(f"      qualifier {_fmt_snak(sp, ents)}")
            for block in op.get("references", []):
                out.append(f"      reference: " + "; ".join(_fmt_snak(sp, ents) for sp in block))

        elif op["op"] == "add_qualifier":
            out.append(f"Change {i} \u2014 ADD qualifier")
            out.append(f"  {_fmt_q_or_placeholder(op['entity'], ents)}")
            out.append(f"    on statement {_fmt_q_or_placeholder(op.get('statement_property', '?'), ents)}"
                       f"  \u2192  {_fmt_q_or_placeholder(op.get('statement_value', '?'), ents)}"
                       f"   [{op['claim']}]")
            out.append(f"      + {_fmt_q_or_placeholder(op['property'], ents)}"
                       f"  \u2192  {_fmt_value(op, ents)}")

        elif op["op"] == "add_reference":
            out.append(f"Change {i} \u2014 ADD reference")
            out.append(f"  {_fmt_q_or_placeholder(op['entity'], ents)}")
            out.append(f"    on statement {_fmt_q_or_placeholder(op.get('statement_property', '?'), ents)}"
                       f"  \u2192  {_fmt_q_or_placeholder(op.get('statement_value', '?'), ents)}"
                       f"   [{op['claim']}]")
            out.append(f"      + reference: " + "; ".join(_fmt_snak(sp, ents) for sp in op["reference"]))

        elif op["op"] == "add_alias":
            out.append(f"Change {i} \u2014 ADD alias")
            out.append(f"  {_fmt_q_or_placeholder(op['entity'], ents)}")
            out.append(f"    also known as ({op.get('lang', 'en')}): {op['value']}")

        elif op["op"] == "create_zobject":
            spec = json.loads((specs or {})[op["spec"]])
            out.append(f"Change {i} \u2014 CREATE {zobject_specs.kind(spec)} on Wikifunctions "
                       f"({{{op.get('placeholder_id') or 'NEW_Z'}}})")
            out += [f"  {ln}" for ln in zobject_specs.describe(spec)]

        else:
            out.append(f"Change {i} \u2014 {op['op']} (unrecognised op kind)")

    return out


def print_request(req: dict, prefix: str = "") -> None:
    p = req["params"]
    print(f"{prefix}POST {p['action']}")
    if p.get("summary"):
        print(f"{prefix}  summary: {p['summary']}")
    for k, v in p.items():
        if k in ("action", "summary", "format"):
            continue
        print(f"{prefix}  {k}: {v}")
    for k, v in req["post"].items():
        try:
            parsed = json.loads(v)
            pretty = json.dumps(parsed, indent=2, ensure_ascii=False)
            for line in pretty.splitlines():
                print(f"{prefix}    {line}")
        except (TypeError, ValueError):
            print(f"{prefix}  {k}: {v}")


# ------------------------- Apply driver -----------------------------

OPS = ("create_item", "add_sense", "add_claim", "add_qualifier", "add_reference", "add_alias", "create_zobject")


def load_proposal(arg: str) -> tuple[dict, Path]:
    path = workspace.find_proposal(arg)
    return json.loads(path.read_text()), path


def load_specs(proposal: dict) -> dict[str, str]:
    """Every spec file the proposal names, as text, so the review code covers what is in them."""
    return {op["spec"]: workspace.find_spec(op["spec"]).read_text()
            for op in proposal.get("ops") or [] if op["op"] == "create_zobject"}


def function_specs(proposal: dict, specs: dict[str, str]) -> dict[str, dict]:
    """The functions this proposal makes, by placeholder."""
    out = {}
    for op in proposal["ops"]:
        if op["op"] == "create_zobject" and op.get("placeholder_id"):
            spec = json.loads(specs[op["spec"]])
            if zobject_specs.kind(spec) == "function":
                out[op["placeholder_id"]] = spec
    return out


def build_zobject(op: dict, specs: dict[str, str], env: dict[str, str], functions: dict[str, dict]) -> dict:
    raw = json.loads(specs[op["spec"]])
    spec = json.loads(resolve_placeholders(specs[op["spec"]], env))
    made_here = _PLACEHOLDER_RE.fullmatch(str(raw.get("function_zid", "")))
    return zobject_specs.emit(spec, functions.get(made_here.group(1)) if made_here else None)


def check_ops(proposal: dict, specs: dict[str, str]) -> None:
    """Everything that can be known to be wrong before the first edit: a bad op at the end of a proposal must not
    be found with the rest of it already live."""
    env: dict[str, str] = {}
    functions = function_specs(proposal, specs)
    for i, op in enumerate(proposal["ops"], 1):
        try:
            if op["op"] not in OPS:
                raise ValueError(f"unknown op kind {op['op']!r}")
            for text in (op.get("entity"), op.get("value"), op.get("lexeme")):
                if isinstance(text, str) and op.get("value_type", "item") == "item":
                    resolve_placeholders(text, env)
            if op["op"] == "add_alias" and not (re.fullmatch(r"[QPL]\d+", op["entity"]) and op["value"].strip()):
                raise ValueError("an alias needs an existing entity's id and a name")
            if op["op"] == "create_zobject":
                build_zobject(op, specs, env, functions)
        except (KeyError, ValueError) as e:
            raise posting.Refused(f"op {i} ({op['op']}): {e.args[0] if e.args else e}") from e
        if op.get("placeholder_id"):
            env[op["placeholder_id"]] = f"Z{99900 + i}" if op["op"] == "create_zobject" else f"Q{99900 + i}"


def request_for(proposal: dict, op: dict, env: dict[str, str]) -> dict:
    """The Wikidata request for one op, its placeholders resolved."""
    if op["op"] == "create_item":
        return build_create_item(op, summary_create_item(proposal, op))
    if op["op"] == "add_sense":
        return build_add_sense(op["lexeme"], op["glosses"], summary_add_sense(proposal, op))
    if op["op"] == "add_reference":
        return build_add_reference(op["claim"], op["reference"], summary_add_reference(proposal, op))
    if op["op"] == "add_alias":
        return build_add_alias(op, summary_add_alias(proposal, op))
    value = resolve_placeholders(op["value"], env)
    if op["op"] == "add_qualifier":
        return build_add_qualifier(op["claim"], op, value, summary_add_qualifier(proposal, {**op, "value": value}))
    entity = resolve_placeholders(op["entity"], env)
    return build_add_claim(entity, op, value, summary_add_claim(proposal, op, value, entity))


def precheck(op: dict, env: dict[str, str]) -> str | None:
    """Read the live statement an op changes; the reason it must not be sent, else None."""
    if op["op"] == "add_qualifier":
        value = op["value"] if _PLACEHOLDER_RE.search(op["value"]) and not env else resolve_placeholders(op["value"], env)
        return check_qualifier_target(op, value=value)
    if op["op"] == "add_reference":
        return check_qualifier_target(op, check_qualifier=False)
    if op["op"] == "add_alias":
        return check_alias(op)
    return None


def result_of(op: dict, r: dict, env: dict[str, str]) -> tuple[dict, str | None]:
    """What an answered edit made, as the file records it, and its new id if it has one."""
    kind = op["op"]
    if kind == "create_item":
        made = r["entity"]["id"]
        return {"op": kind, "placeholder": op.get("placeholder_id"), "result_qid": made}, made
    if kind == "add_sense":
        made = r["sense"]["id"]
        return {"op": kind, "lexeme": op["lexeme"], "placeholder": op.get("placeholder_id"),
                "result_sense_id": made}, made
    if kind == "add_reference":
        return {"op": kind, "entity": op["entity"], "claim": op["claim"],
                "reference_hash": r.get("reference", {}).get("hash")}, None
    if kind == "add_alias":
        return {"op": kind, "entity": op["entity"], "lang": op.get("lang", "en"), "value": op["value"]}, None
    out = {"op": kind, "entity": resolve_placeholders(op["entity"], env), "property": op["property"],
           "value": resolve_placeholders(op["value"], env)}
    out["claim_id" if kind == "add_claim" else "claim"] = (
        r.get("claim", {}).get("id") if kind == "add_claim" else op["claim"])
    return out, None


def post_zobject(session, op: dict, obj: dict, summary: str) -> dict:
    """Wikifunctions' answer in the shape the Wikidata ones have: `error`, or what was made."""
    r = session.create(json.dumps(obj), summary)
    if "error" in r:
        return r
    zid = r.get("wikilambda_edit", {}).get("title")
    return {"zid": zid} if zid else {"error": {"code": "no-title", "info": json.dumps(r)[:500]}}


def wikidata_session():
    from wikidata_session import WikidataSession
    session = WikidataSession()
    session._login()
    return session


def wikifunctions_session():
    from wikifunctions_edit import WikifunctionsSession, load_env
    token = load_env().get("WF_OAUTH_TOKEN")
    if not token:
        raise posting.Refused("WF_OAUTH_TOKEN must be set in .env")
    session = WikifunctionsSession(token)
    session.get_csrf_token()
    return session


def post_ops(proposal: dict, journal: posting.Journal, specs: dict[str, str]) -> None:
    """Send each op once, the journal saved before it goes and after it is answered."""
    kinds = {op["op"] for op in proposal["ops"]}
    wd = wikidata_session() if kinds - {"create_zobject"} else None
    wf = wikifunctions_session() if "create_zobject" in kinds else None
    functions, total = function_specs(proposal, specs), len(proposal["ops"])
    for i, op in enumerate(proposal["ops"], 1):
        print(f"\n  Op {i}/{total}: {op['op']}")
        if journal.done(i):
            print("    = landed in the earlier post; skipping")
            continue
        if op["op"] == "create_zobject":
            obj = build_zobject(op, specs, journal.env, functions)
            summary = summary_create_zobject(proposal, op, json.loads(specs[op["spec"]]))
            journal.sent(i)
            r = post_zobject(wf, op, obj, summary)
        else:
            if problem := precheck(op, journal.env):
                raise RuntimeError(f"op {i} pre-check failed for {op.get('claim') or op['entity']}: {problem}")
            req = request_for(proposal, op, journal.env)
            if op["op"] == "add_claim":
                entity, value = (resolve_placeholders(op[k], journal.env) for k in ("entity", "value"))
                if claim_exists(entity, op["property"], value, op.get("value_type", "item"), op.get("precision")):
                    print(f"    = already present on {entity}; skipping")
                    journal.finish(i, {"op": "add_claim", "entity": entity, "property": op["property"],
                                       "value": value, "skipped": "already present"})
                    continue
            journal.sent(i)
            try:
                r = post_with_maxlag_retry(wd, req["params"], req["post"])
            except GaveUp as e:
                r = {"error": {"code": "maxlag", "info": str(e)}}
        if "error" in r:
            journal.failed(i, r["error"])
            raise RuntimeError(f"op {i} ({op['op']}) was refused by the wiki: {r['error']}")
        if op["op"] == "create_zobject":
            made = r["zid"]
            result = {"op": op["op"], "placeholder": op.get("placeholder_id"), "spec": op["spec"], "result_zid": made}
        else:
            result, made = result_of(op, r, journal.env)
        journal.finish(i, result, op.get("placeholder_id"), made)
        print(f"    \u2713 {made or result.get('claim_id') or result.get('claim') or result.get('value')}")
        time.sleep(INTER_EDIT_SLEEP)


def show(proposal: dict, specs: dict[str, str], code: str, payloads: bool) -> None:
    from wd_common import wbgetentities
    ref_ids = _gather_ref_ids(proposal)
    ents = wbgetentities(sorted(ref_ids), props="labels|descriptions|claims") if ref_ids else {}
    print("Semantic diff (the wikis after applying this proposal):")
    for line in render_semantic_diff(proposal, ents, specs):
        print(line)
    problems = [f"op {i}: {why}" for i, op in enumerate(proposal["ops"], 1) if (why := precheck(op, {}))]
    if payloads:
        print("\n" + "-" * 72 + "\nRaw API payloads (the diff above is authoritative):")
        env = {op["placeholder_id"]: f"<{op['placeholder_id']}>" for op in proposal["ops"] if op.get("placeholder_id")}
        for i, op in enumerate(proposal["ops"], 1):
            if op["op"] != "create_zobject":
                print(f"\n  Op {i}: {op['op']}")
                print_request(request_for(proposal, op, env), prefix="    ")
    print("\n" + "-" * 72)
    print(f"Every edit summary ends: {AI_DISCLOSURE}")
    if problems:
        print("Not postable as it stands:\n  " + "\n  ".join(problems))
    print(f"Review code: {code}")


def main() -> int:
    global MAXLAG
    # No shortened options: `--app` would post without matching the ask rule on `--apply` (.claude/settings.json).
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    ap.add_argument("path", nargs="?")
    ap.add_argument("--slug")
    ap.add_argument("--show-payload", action="store_true", help="also show the raw API payloads")
    ap.add_argument("--apply", action="store_true", help="Actually post. Default is to show the proposal only.")
    ap.add_argument("--reviewed", metavar="CODE", help="the review code of what the person read")
    ap.add_argument("--resume", action="store_true", help="take up a post that stopped partway")
    ap.add_argument("--unanswered", metavar="ANSWER",
                    help="with --resume, for an edit sent and never answered: `lost`, or `landed:ID`")
    ap.add_argument("--maxlag", default=MAXLAG,
                    help=f"maxlag seconds sent with each write (default {MAXLAG}).")
    args = ap.parse_args()
    MAXLAG = args.maxlag
    if not args.path and not args.slug:
        ap.error("Specify a proposal path or --slug")

    try:
        proposal, path = load_proposal(args.path or args.slug)
        print("=" * 72)
        print(f"{'POSTING' if args.apply else 'FOR REVIEW'}: {proposal.get('slug', '?')} "
              f"({workspace.state(proposal)})")
        print("=" * 72)
        if not proposal.get("ops"):
            print("This proposal has no ops (investigate-only). Nothing to apply.")
            return 0
        specs = load_specs(proposal)
        code = posting.review_code(proposal, specs, AI_DISCLOSURE)
        if not args.apply:
            check_ops(proposal, specs)
            show(proposal, specs, code, args.show_payload)
            return 0
        posting.person_only()
        posting.check(proposal, code, args.reviewed, args.resume)
        check_ops(proposal, specs)
        journal = posting.Journal(proposal, path, code)
        if n := journal.unanswered():
            if not args.unanswered:
                raise posting.Refused(
                    f"op {n} was sent and its answer never came, so it may be live. Look at the account's "
                    "contributions, then add --unanswered lost, or --unanswered landed:ID")
            journal.settle(n, args.unanswered, proposal["ops"][n - 1].get("placeholder_id"))
        post_ops(proposal, journal, specs)
        journal.close()
        print(f"\nPosted. Recorded in {path}")
        if any(op["op"] == "create_zobject" for op in proposal["ops"]):
            print("New implementations and testers are not connected: the person connects them on the function's page.")
        return 0
    except (posting.Refused, FileNotFoundError) as e:
        print(f"wd_apply: nothing sent: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        print(f"wd_apply: stopped: {e}\nWhat landed is recorded in the proposal; `--resume` takes it up.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
