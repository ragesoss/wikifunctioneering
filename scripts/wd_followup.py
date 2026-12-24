#!/usr/bin/env python3
"""Are the posted edits still there? Read each one back from the live wikis.

A reverted edit is the community saying something, and it is easy to miss:
two of this harness's first proposals were undone within hours. This reads
every posted proposal's edits (one request for each 50 entities, no login) and
names those that are gone, with what was done to the page straight after.

Once a loss is understood, write why in the proposal, as `"settled": "..."`: it
is then counted and no longer reported, so a new loss stands out.

Usage:
    python3 scripts/wd_followup.py                  # every posted proposal
    python3 scripts/wd_followup.py --slug X         # one, straight after posting it
    python3 scripts/wd_followup.py --json

Exit 1 when anything is gone and not settled, else 0. An edit recorded without
an id (an old proposal, or one confirmed by hand) is said to be unchecked.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse

import workspace
from config import WF_API, WIKIDATA_API
from wd_common import _http_get_json, wbgetentities

THERE, GONE, SETTLED, UNCHECKED = "there", "gone", "gone and settled", "unchecked"


def entity_of(result: dict) -> str | None:
    """The page an edit is on: an item, or the lexeme of a sense."""
    eid = result.get("result_qid") or result.get("result_sense_id") or result.get("entity")
    return eid.split("-")[0] if eid else None


def statements(entity: dict) -> list[dict]:
    """An entity's statements, a lexeme's senses' and forms' among them."""
    holders = [entity, *(entity.get("senses") or []), *(entity.get("forms") or [])]
    return [c for h in holders for cs in (h.get("claims") or {}).values() for c in cs]


def verdict(result: dict, ents: dict, zids: set[str]) -> str:
    if zid := result.get("result_zid"):
        return THERE if zid in zids else GONE
    page = entity_of(result)
    if not page or result.get("skipped"):
        return UNCHECKED
    entity = ents.get(page)
    if entity is None or "missing" in entity:
        return GONE
    if result.get("result_qid"):
        return THERE if entity.get("id") == page else GONE  # merged into another
    if sense := result.get("result_sense_id"):
        return THERE if any(s["id"] == sense for s in entity.get("senses") or []) else GONE
    if result["op"] == "add_alias":
        lang = result["lang"]  # a name made the label since is still there
        names = [entity.get("labels", {}).get(lang, {}), *entity.get("aliases", {}).get(lang, [])]
        return THERE if any(n.get("value") == result["value"] for n in names) else GONE
    guid = result.get("claim_id") or result.get("claim")
    if not guid:
        return UNCHECKED
    found = next((c for c in statements(entity) if c["id"].lower() == guid.lower()), None)
    if found is None:
        return GONE
    if result["op"] == "add_qualifier":
        return THERE if result["value"] in json.dumps(found.get("qualifiers", {}).get(result["property"], [])) else GONE
    if result["op"] == "add_reference" and result.get("reference_hash"):
        return THERE if any(r["hash"] == result["reference_hash"] for r in found.get("references", [])) else GONE
    return THERE


def live_zids(zids: list[str]) -> set[str]:
    out: set[str] = set()
    for i in range(0, len(zids), 50):
        q = urllib.parse.urlencode({"action": "query", "titles": "|".join(zids[i:i + 50]), "format": "json",
                                    "formatversion": "2"})
        out |= {p["title"] for p in _http_get_json(f"{WF_API}?{q}")["query"]["pages"] if not p.get("missing")}
    return out


def next_edits(page: str, since: str, limit: int = 6) -> list[str]:
    """The page's edits from the post on: ours, then whatever undid them."""
    title = f"Lexeme:{page}" if page.startswith("L") else page
    q = urllib.parse.urlencode({"action": "query", "prop": "revisions", "titles": title, "rvlimit": limit,
                                "rvdir": "newer", "rvstart": since, "rvprop": "timestamp|user|comment",
                                "format": "json", "formatversion": "2"})
    pages = _http_get_json(f"{WIKIDATA_API}?{q}")["query"]["pages"]
    return [f"{r['timestamp'][:16]} {r.get('user', '?')}: {r.get('comment', '')[:140]}"
            for r in pages[0].get("revisions", [])]


def read_back(proposals: dict[str, dict]) -> list[dict]:
    edits = [(slug, r) for slug, p in proposals.items() for r in (p.get("posted") or {}).get("ops", [])]
    pages = sorted({e for _, r in edits if (e := entity_of(r)) and e[0] in "QLP"})
    zids = sorted({r["result_zid"] for _, r in edits if r.get("result_zid")})
    ents = wbgetentities(pages, props="claims|labels|aliases") if pages else {}
    live = live_zids(zids) if zids else set()
    settled = {slug for slug, p in proposals.items() if p.get("settled")}
    rows = [{"slug": slug, "op": r["op"], "on": r.get("result_zid") or r.get("result_sense_id") or r.get("result_qid")
             or r.get("entity"), "what": f"{r['property']}={r.get('value')}" if r.get("property") else r.get("value", ""),
             "page": entity_of(r), "state": verdict(r, ents, live)}
            for slug, r in edits if r.get("op")]
    for row in rows:
        if row["state"] == GONE and row["slug"] in settled:
            row["state"] = SETTLED
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Are the posted edits still there?")
    ap.add_argument("--slug")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    slugs = [args.slug] if args.slug else [r["slug"] for r in workspace.survey() if r["state"] == "posted"]
    proposals = {s: json.loads(workspace.find_proposal(s).read_text()) for s in slugs}
    rows = read_back(proposals)
    gone = [r for r in rows if r["state"] == GONE]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 1 if gone else 0
    count = {s: sum(r["state"] == s for r in rows) for s in (THERE, GONE, SETTLED, UNCHECKED)}
    print(f"{len(rows)} edits in {len(slugs)} proposals: " + ", ".join(f"{n} {s}" for s, n in count.items() if n))
    for r in gone:
        print(f"  GONE  {r['slug']}: {r['op']} on {r['on']} {r['what']}")
    for page, slug in sorted({(r["page"], r["slug"]) for r in gone if r["page"]}):
        print(f"  {page} from {slug}'s last edit on:")
        for line in next_edits(page, proposals[slug]["posted"]["posted_at"]):
            print(f"    {line}")
    return 1 if gone else 0


if __name__ == "__main__":
    sys.exit(main())
