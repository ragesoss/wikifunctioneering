"""The review page's content: one proposal set against the live wiki, as HTML.

Everything a proposal would send is on the page, in the place it would have on
the item: new statements beside the ones already there, each with its
qualifiers and references. The review code is the posting tool's own
(scripts/posting.py), so the page and `wd_apply.py` speak of the same thing.

Nothing here reads the network: `live(ids)` is given, and scripts/review.py
serves the result. Proposals and wiki text are data: all of it is escaped.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path

import posting
import wd_apply as A
import workspace
import zobject_specs

WIKIDATA = "https://www.wikidata.org/wiki/"
MONTHS = ("January February March April May June July August September October November December").split()
HERE = Path(__file__).parent
# Pinned, and refused by the browser if the file is ever not this one. zblocks loads the same release.
BLOCKLY = "https://unpkg.com/blockly@11.2.2"
BLOCKLY_HASH = "sha384-yfXdnKEtrB0xdlNxau6Dh+gzKXBCCWJCxSVS3usYOHgu9BXHMOotNuWSUu4A/QPO"


# ------------------------- What is shown ----------------------------

@dataclass
class Row:
    """A statement, and which parts of it the proposal adds."""
    statement: dict
    op: int = 0          # the edit that touches it; 0 when none does
    new: bool = False    # the whole statement is added
    added: list = field(default_factory=list)  # ids of the added snaks and reference blocks
    note: str = ""


@dataclass
class Card:
    """One entity the proposal makes or changes."""
    key: str
    entity: dict = field(default_factory=dict)
    makes: dict | None = None  # the op that creates it
    op: int = 0
    aliases: list = field(default_factory=list)  # (lang, value, op, note)
    rows: list = field(default_factory=list)


def snak(spec: dict) -> dict:
    """A proposal's value in the wiki's own shape; a placeholder keeps its name."""
    name = A._PLACEHOLDER_RE.fullmatch(str(spec["value"]))
    if name and spec.get("value_type", "item") == "item":
        return {"snaktype": "value", "property": spec["property"],
                "datavalue": {"type": "placeholder", "value": name.group(1)}}
    return A._snak(spec)


def statement(spec: dict) -> dict:
    out = {"mainsnak": snak(spec), "qualifiers": {}, "references": []}
    for q in spec.get("qualifiers") or []:
        out["qualifiers"].setdefault(q["property"], []).append(snak(q))
    out["references"] = [reference(block) for block in spec.get("references") or []]
    return out


def reference(block: list[dict]) -> dict:
    snaks: dict[str, list] = {}
    for sp in block:
        snaks.setdefault(sp["property"], []).append(snak(sp))
    return {"snaks": snaks}


def claims(entity: dict) -> dict:
    found = entity.get("claims") or {}  # the wiki writes an empty map as []
    return found if isinstance(found, dict) else {}


def part(entity: dict, key: str) -> dict:
    """The sense or form a key names, inside its lexeme."""
    return next((p for p in (entity.get("senses") or []) + (entity.get("forms") or []) if p["id"] == key), entity)


def same_value(live: dict, spec: dict, value: str) -> bool:
    return A._value_matches(live["mainsnak"].get("datavalue", {}).get("value"), value,
                            spec.get("value_type", "item"), spec.get("precision"))


def build(proposal: dict, live: Callable[[list[str]], dict]) -> list[Card]:
    """The entities a proposal touches, each as it is now with the proposal's additions placed in it."""
    ops = proposal.get("ops") or []
    env = {**(proposal.get("posted") or {}).get("placeholder_env", {}), **(proposal.get("posting") or {}).get("env", {})}
    posted = bool(proposal.get("posted"))

    def named(key: str) -> str:
        m = A._PLACEHOLDER_RE.fullmatch(key)
        return env.get(m.group(1), key) if m else key

    keys = [named(op.get("entity") or op.get("lexeme") or "") for op in ops]
    pages = live(sorted({k.split("-")[0] for k in [*keys, *env.values()] if re.match(r"[QPL]\d", k)}))
    cards: dict[str, Card] = {}

    def card(key: str) -> Card:
        if key not in cards:
            cards[key] = Card(key, part(pages.get(key.split("-")[0], {}), key))
            cards[key].rows = [Row(st) for sts in claims(cards[key].entity).values() for st in sts]
        return cards[key]

    for n, op in enumerate(ops, 1):
        kind = op["op"]
        if kind in ("create_item", "add_sense"):
            c = card(named("{%s}" % (op.get("placeholder_id") or f"NEW_{n}")))
            c.makes, c.op = op, n
            for cl in op.get("claims") or []:
                add_statement(c, cl, cl["value"], n, posted)
        elif kind == "add_claim":
            add_statement(card(named(op["entity"])), op, named(op["value"]) if op.get("value_type", "item") == "item"
                          else op["value"], n, posted)
        elif kind == "add_alias":
            c = card(named(op["entity"]))
            lang = op.get("lang", "en")
            there = op["value"] in [a["value"] for a in (c.entity.get("aliases") or {}).get(lang, [])]
            c.aliases.append((lang, op["value"], n, "Posted" if there and posted else ""))
        elif kind in ("add_qualifier", "add_reference"):
            c = card(named(op["entity"]))
            row = next((r for r in c.rows if r.statement.get("id", "").lower() == op["claim"].lower()), None)
            if row is None:  # said by the tool's own check too; what was meant is still shown
                row = Row(statement({"property": op.get("statement_property", "P0"), "value": op.get("statement_value", "?"),
                                     "value_type": op.get("statement_value_type", "item"),
                                     "precision": op.get("statement_precision")}),
                          note="This statement was not found on the item")
                c.rows.append(row)
            row.op = n
            row.statement = json.loads(json.dumps(row.statement))
            if kind == "add_reference":
                block = reference(op["reference"])
                row.statement.setdefault("references", []).append(block)
                row.added.append(id(block))
            else:
                held = row.statement.setdefault("qualifiers", {}).setdefault(op["property"], [])
                value = named(op["value"])
                match = next((q for q in held if A._value_matches(q.get("datavalue", {}).get("value"), value,
                              op.get("value_type", "item"), op.get("precision"))), None)
                if match is None:
                    match = snak({**op, "value": value})
                    held.append(match)
                row.added.append(id(match))
    return list(cards.values())


def add_statement(c: Card, spec: dict, value: str, n: int, posted: bool) -> None:
    for row in c.rows:
        if not row.new and row.statement["mainsnak"].get("property") == spec["property"] and \
                same_value(row.statement, spec, value):
            row.op, row.new = n, True
            row.note = "Posted" if posted else "Already on the item, so this edit would be skipped"
            if spec.get("references") and not posted:
                row.note += ", its references too"
                row.statement = {**row.statement, "references": (row.statement.get("references") or [])
                                 + statement(spec)["references"]}
            return
    c.rows.append(Row(statement({**spec, "value": value}), n, True))


def ids_shown(cards: list[Card]) -> set[str]:
    """Every id on the page that needs a name."""
    out: set[str] = set()

    def see(s: dict) -> None:
        out.add(s["property"])
        v = s.get("datavalue", {}).get("value")
        if isinstance(v, dict):
            if v.get("id"):
                out.add(v["id"].split("-")[0])
            unit = str(v.get("unit", "")).rsplit("/", 1)[-1]
            if unit.startswith("Q"):
                out.add(unit)

    for c in cards:
        for r in c.rows:
            see(r.statement["mainsnak"])
            for sts in (r.statement.get("qualifiers") or {}).values():
                for s in sts:
                    see(s)
            for block in (r.statement.get("references") or []) if r.op else []:
                for sts in block["snaks"].values():
                    for s in sts:
                        see(s)
    return out


# ------------------------- Values as text ---------------------------

def pick(texts: dict | None) -> str:
    texts = texts or {}
    return next((texts[lg]["value"] for lg in ("en", "mul") if lg in texts), "")


def name_of(ents: dict, eid: str) -> str:
    ent = ents.get(eid) or {}
    lemmas = ent.get("lemmas") or {}
    return pick(ent.get("labels")) or pick(lemmas) or next((x["value"] for x in lemmas.values()), "") or eid


def link(url: str, text: str, title: str = "") -> str:
    if not re.match(r"https?://", url):
        return escape(text)
    return (f'<a href="{escape(url)}" target="_blank" rel="noreferrer noopener"'
            + (f' title="{escape(title)}"' if title else "") + f">{escape(text)}</a>")


def entity_link(eid: str, ents: dict, text: str = "") -> str:
    page = eid.replace("-", "#")
    prefix = {"L": "Lexeme:", "P": "Property:"}.get(eid[:1], "")
    if text:
        return link(WIKIDATA + prefix + page, text)
    return f'{link(WIKIDATA + prefix + page, name_of(ents, eid.split("-")[0]))} <small>{escape(eid)}</small>'


def when(v: dict) -> str:
    m = re.match(r"([+-])(\d+)-(\d\d)-(\d\d)", v.get("time", ""))
    if not m:
        return str(v.get("time"))
    year, month, day, precision = int(m[2]), int(m[3]), int(m[4]), v.get("precision", 11)
    if precision == 7:
        n = (year - 1) // 100 + 1
        text = f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')} century"
    elif precision == 8:
        text = f"{year // 10 * 10}s"
    elif precision >= 10 and month:
        text = (f"{day} " if precision >= 11 and day else "") + f"{MONTHS[month - 1]} {year}"
    elif precision == 9:
        text = str(year)
    else:
        text = f"{v['time']} (precision {precision})"
    return text + (" BCE" if m[1] == "-" else "") + (" (Julian)" if "Q1985786" in v.get("calendarmodel", "") else "")


def value(s: dict, ents: dict) -> str:
    if s.get("snaktype") != "value" and "datavalue" not in s:
        return "<em>no value</em>" if s.get("snaktype") == "novalue" else "<em>unknown value</em>"
    v, kind = s["datavalue"]["value"], s["datavalue"]["type"]
    prop = ents.get(s["property"]) or {}
    if kind == "placeholder":
        return f'<em>the new entry</em> <small>{{{escape(v)}}}</small>'
    if kind == "wikibase-entityid":
        return entity_link(v["id"], ents)
    if kind == "time":
        return escape(when(v))
    if kind == "monolingualtext":
        return f'“{escape(v["text"])}” <small>{escape(v["language"])}</small>'
    if kind == "quantity":
        unit = str(v.get("unit", "")).rsplit("/", 1)[-1]
        return escape(v["amount"].lstrip("+")) + (f" {entity_link(unit, ents)}" if unit.startswith("Q") else "")
    if kind == "globecoordinate":
        return escape(f"{v['latitude']}, {v['longitude']}")
    if kind != "string":
        return f"<code>{escape(json.dumps(v, ensure_ascii=False))}</code>"
    datatype = s.get("datatype") or prop.get("datatype")
    if datatype == "url":
        return link(v, v)
    if datatype == "commonsMedia":
        return link("https://commons.wikimedia.org/wiki/File:" + v.replace(" ", "_"), v)
    if datatype == "external-id":
        pattern = next((c["mainsnak"]["datavalue"]["value"] for c in claims(prop).get("P1630", [])
                        if c["mainsnak"].get("datavalue")), "")
        return link(pattern.replace("$1", v), v) if pattern else escape(v)
    return escape(v)


def prose(text: str) -> str:
    """The proposal's own words, its links and ids made clickable."""
    out, last = [], 0
    for m in re.finditer(r"https?://[^\s<>\"']+[^\s<>\"'.,;:)]|\b(?:[QP]|(?<!\w)Z)\d{2,}\b", text):
        out.append(escape(text[last:m.start()]))
        t = m.group()
        url = t if t.startswith("http") else ("https://www.wikifunctions.org/wiki/" if t[0] == "Z" else
                                              WIKIDATA + ("Property:" if t[0] == "P" else "")) + t
        out.append(link(url, t))
        last = m.end()
    return "".join(out) + escape(text[last:])


# ------------------------- The page ---------------------------------

def tag(n: int, note: str = "") -> str:
    return f'<b class="tag{" quiet" if note else ""}">{escape(note) if note else "New"}</b><small>edit {n}</small>'


def snaks_html(groups: dict, ents: dict, added: list) -> str:
    return "".join(f'<div{" class=add" if id(s) in added else ""}><dt>{escape(name_of(ents, p))} <small>{escape(p)}</small></dt>'
                   f"<dd>{value(s, ents)}</dd></div>" for p, sts in groups.items() for s in sts)


def row_html(r: Row, ents: dict, seen: dict) -> str:
    """`seen`: each reference already written out, with the statement it was on; a repeat of one is folded."""
    st = r.statement
    skipped = r.note.startswith("Already")
    out = [f'<li class="{"add" if r.new and not skipped else ""}"><div class="val"><span>{value(st["mainsnak"], ents)}</span>'
           + (f'<span class="mark">{tag(r.op, r.note)}</span>' if r.new or r.note else "") + "</div>"]
    if st.get("rank", "normal") != "normal":
        out.append(f"<p class=rank>Rank: {escape(st['rank'])}</p>")
    if quals := st.get("qualifiers"):
        out.append(f"<dl>{snaks_html(quals, ents, r.added)}</dl>")
        if not r.new and r.op and any(id(s) in r.added for sts in quals.values() for s in sts):
            out.append(f'<p class="mark">{tag(r.op)}<small>qualifier</small></p>')
    refs = st.get("references") or []
    if r.op:
        for i, block in enumerate(refs, 1):
            fresh = id(block) in r.added
            title, body = f"Reference {i}", f"<dl>{snaks_html(block['snaks'], ents, [])}</dl>"
            first = seen.setdefault(body, (id(r), i, name_of(ents, st["mainsnak"]["property"])))
            if first[0] != id(r):
                out.append(f'<details class="ref{" add" if fresh else ""}"><summary>{title}{" " + tag(r.op) if fresh else ""}'
                           f"<small>the same as reference {first[1]} for {escape(first[2])}</small></summary>{body}</details>")
            else:
                out.append(f'<div class="ref{" add" if fresh else ""}"><h4>{title}{" " + tag(r.op) if fresh else ""}</h4>{body}</div>')
        if r.new and not refs and (ents.get(st["mainsnak"]["property"]) or {}).get("datatype") != "external-id":
            out.append('<p class="none">No reference</p>')
    elif refs:
        out.append(f'<p class="none">{len(refs)} reference{"s" * (len(refs) > 1)}</p>')
    return "".join(out) + "</li>"


def group_html(pid: str, rows: list[Row], ents: dict, seen: dict) -> str:
    return (f'<section class="prop"><h3>{link(WIKIDATA + "Property:" + pid, name_of(ents, pid))} <small>{escape(pid)}</small></h3>'
            f"<ul>{''.join(row_html(r, ents, seen) for r in rows)}</ul></section>")


def words(title: str, inner: str) -> str:
    return f'<section class="prop"><h3>{title}</h3><ul>{inner}</ul></section>'


def title_of(c: Card, ents: dict) -> str:
    if c.makes and c.makes["op"] == "add_sense":
        return name_of(ents, c.makes["lexeme"])
    if c.makes:
        texts = c.makes.get("labels") or {}
        return texts.get("en") or next(iter(texts.values()), c.key)
    if "-" in c.key:
        return name_of(ents, c.key.split("-")[0])
    return name_of({c.key: c.entity}, c.key)


def card_html(c: Card, ents: dict, seen: dict, posted: bool) -> str:
    known = not c.key.startswith("{")
    what = {None: "", "create_item": "New item", "add_sense": "New sense"}[c.makes and c.makes["op"]]
    head = f'<header><h2>{escape(title_of(c, ents))}</h2>'
    head += f"<p>{entity_link(c.key, {}, c.key) if known else ''}"
    head += (f' <b class="tag">{escape(what)}</b><small>edit {c.op}</small>' if what else "") + "</p>"
    if not c.makes and (about := pick(c.entity.get("descriptions")) or pick(c.entity.get("glosses"))):
        head += f"<p>{escape(about)}</p>"
    out = [head + "</header>"]
    line = lambda text, lang, n, note="Posted" if posted else "": (f'<li class="add"><div class="val"><span>{escape(text)} <small>{escape(lang)}</small></span>'
                                           f'<span class="mark">{tag(n, note)}</span></div></li>')
    if c.makes:
        for key, title in (("labels", "Label"), ("descriptions", "Description"), ("glosses", "Gloss")):
            if c.makes.get(key):
                out.append(words(title, "".join(line(t, lg, c.op) for lg, t in c.makes[key].items())))
        if c.makes.get("aliases"):
            out.append(words("Also known as", "".join(line(t, lg, c.op) for lg, ts in c.makes["aliases"].items() for t in ts)))
    if c.aliases:
        fresh = {(lg, t) for lg, t, _, _ in c.aliases}
        old = "".join(f'<li><div class="val"><span>{escape(a["value"])} <small>{escape(lg)}</small></span></div></li>'
                      for lg, al in (c.entity.get("aliases") or {}).items() for a in al if (lg, a["value"]) not in fresh)
        out.append(words("Also known as", "".join(line(t, lg, n, note) for lg, t, n, note in c.aliases) + old))
    groups: dict[str, list[Row]] = {}
    for r in c.rows:
        groups.setdefault(r.statement["mainsnak"]["property"], []).append(r)
    changed = {p: sorted(rs, key=lambda r: not r.op) for p, rs in groups.items() if any(r.op for r in rs)}
    rest = {p: rs for p, rs in groups.items() if p not in changed}
    out += [group_html(p, rs, ents, seen) for p, rs in sorted(changed.items(), key=lambda kv: min(r.op for r in kv[1] if r.op))]
    if rest:
        n = sum(map(len, rest.values()))
        out.append(f'<details class="rest"{" open" if n <= 12 else ""}><summary>Already there, not touched: {n} '
                   f'statement{"s" * (n > 1)}</summary>{"".join(group_html(p, rs, ents, seen) for p, rs in rest.items())}</details>')
    return f'<article class="card">{"".join(out)}</article>'


def subjects(proposal: dict) -> list[str]:
    """What a proposal is about, for the list of them: ids to be named, and names it gives itself."""
    env = (proposal.get("posted") or {}).get("placeholder_env", {})
    out = []
    for op in proposal.get("ops") or []:
        if op["op"] == "create_item":
            out.append("=" + (op.get("labels") or {}).get("en", "New item"))
        elif op["op"] == "create_zobject":
            try:
                spec = json.loads(workspace.find_spec(op["spec"]).read_text())
            except (FileNotFoundError, ValueError):
                continue
            if zobject_specs.kind(spec) == "function":
                out.append("=" + spec["label"])
        elif re.match(r"[QPL]\d", key := env.get(str(op.get("entity")).strip("{}"), op.get("entity") or op.get("lexeme") or "")):
            out.append(key.split("-")[0])
    return list(dict.fromkeys(out))


def and_list(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def heading(names: list[str]) -> str:
    names = list(dict.fromkeys(names))
    return and_list(names if len(names) < 4 else [*names[:2], f"{len(names) - 2} more"])


def lede(cards: list[Card], zobjects: list[dict], ents: dict, posted: bool) -> str:
    said = []
    for what, name in (("create_item", "a new item"), ("add_sense", "a new sense")):
        if any(c.makes and c.makes["op"] == what for c in cards):
            said.append(name)
    if n := sum(len(c.aliases) for c in cards):
        said.append(f"{n} more names" if n > 1 else "another name")
    said += [name_of(ents, r.statement["mainsnak"]["property"]) for c in cards if not c.makes
             for r in sorted(c.rows, key=lambda r: r.op) if r.op and r.new]
    said += [f"a {part} on {name_of(ents, r.statement['mainsnak']['property'])}" for c in cards for r in c.rows
             if r.op and not r.new for part in (["reference"] if any(id(b) in r.added for b in r.statement.get("references") or [])
                                                else ["qualifier"])]
    kinds = [zobject_specs.kind(z) for z in zobjects]
    said += [f"{n} new {k}s" if (n := kinds.count(k)) > 1 else f"a new {k}" for k in dict.fromkeys(kinds)]
    return f"{'Added' if posted else 'Adds'} {and_list(said)}" if said else "Nothing to post: notes only"


def summary(proposal: dict, op: dict, specs: dict[str, str]) -> str:
    """The line the wiki's public history will show for one edit."""
    kind = op["op"]
    if kind == "create_zobject":
        text = A.summary_create_zobject(proposal, op, json.loads(specs[op["spec"]]))
    elif kind == "add_claim":
        text = A.summary_add_claim(proposal, op, op["value"], op["entity"])
    else:
        text = {"create_item": A.summary_create_item, "add_sense": A.summary_add_sense,
                "add_qualifier": A.summary_add_qualifier, "add_reference": A.summary_add_reference,
                "add_alias": A.summary_add_alias}[kind](proposal, op)
    return A._PLACEHOLDER_RE.sub("(the new ID)", text)


def objects_of(proposal: dict, specs: dict[str, str]) -> list[dict]:
    """The Wikifunctions objects just as they would be sent, a new function's ID still its placeholder."""
    functions, out = A.function_specs(proposal, specs), []
    env = {op["placeholder_id"]: f"{{{op['placeholder_id']}}}" for op in proposal["ops"] if op.get("placeholder_id")}
    for op in proposal.get("ops") or []:
        if op["op"] == "create_zobject":
            spec = json.loads(specs[op["spec"]])
            out.append({"id": op.get("placeholder_id"), "kind": zobject_specs.kind(spec), "label": spec.get("label", "?"),
                        "object": A.build_zobject(op, specs, env, functions), "text": zobject_specs.describe(spec)})
    return out


def objects_html(objects: list[dict], nonce: str, blocks: bool) -> str:
    """Blocks to read and run, drawn by review_blocks.js, over each object as text, which is all there is without it."""
    exact = "".join(f'<details class="exact" open><summary>{escape(o["label"])} <small>new {o["kind"]}, as text</small></summary>'
                    f'<pre>{escape(chr(10).join(o["text"]))}</pre><details><summary>Exactly what is sent</summary>'
                    f'<pre>{escape(json.dumps(o["object"], ensure_ascii=False, indent=1))}</pre></details></details>' for o in objects)
    exact = f'<article class="card"><header><h2>As text</h2></header>{exact}</article>'
    if not blocks:
        return ('<p class="note">To see this as blocks and run it, clone <a href="https://github.com/ragesoss/zblocks">zblocks</a> '
                f"into this folder, or set WF_ZBLOCKS to where it is.</p>{exact}")
    data = json.dumps([{k: o[k] for k in ("id", "kind", "label", "object")} for o in objects], ensure_ascii=False).replace("<", "\\u003c")
    return (f'<div id="blocks" hidden></div>{exact}<script type="application/json" id="zobjects" nonce="{nonce}">{data}</script>'
            f'<script src="{BLOCKLY}/blockly.min.js" integrity="{BLOCKLY_HASH}" crossorigin="anonymous" nonce="{nonce}"></script>'
            f'<script type="module" src="/review_blocks.js" nonce="{nonce}"></script>')


def code_of(proposal: dict) -> str:
    return posting.review_code(proposal, A.load_specs(proposal), A.AI_DISCLOSURE)


def rail(rows: list[dict], here: str) -> str:
    def items(states: tuple) -> str:
        return "".join(f'<li><a href="/p/{escape(r["slug"])}"{" aria-current=page" if r["slug"] == here else ""}>'
                       f'{escape(r.get("title") or r["slug"])}'
                       + (f"<small>{escape(r['slug'])}</small>" if r.get("title") else "") + "</a>"
                       + (f"<b>{escape(r['state'])}</b>" if r["state"] in ("partial", "unreadable") else "") + "</li>"
                       for r in rows if r["state"] in states)
    out = []
    for title, states, always in (("To review", ("draft", "partial", "unreadable"), True), ("Backlog", ("backlog",), False),
                                  ("Posted", ("posted",), False)):
        n = sum(r["state"] in states for r in rows)
        shown = always or any(r["slug"] == here and r["state"] in states for r in rows)
        if n:
            out.append(f'<details{" open" if shown else ""}><summary>{title} <small>{n}</small></summary><ul>{items(states)}</ul></details>')
    return "".join(out) or "<p>No proposals yet.</p>"


def page(proposal: dict, live: Callable[[list[str]], dict], rows: list[dict], nonce: str, blocks: bool = False) -> str:
    slug, state = proposal.get("slug", "?"), workspace.state(proposal)
    ops, problems, cards, ents, specs = proposal.get("ops") or [], [], [], {}, {}
    try:
        specs = A.load_specs(proposal)
        if ops and state != "posted":
            A.check_ops(proposal, specs)
    except (posting.Refused, FileNotFoundError, ValueError, KeyError) as x:
        problems.append(str(x))
    try:
        cards = build(proposal, live)
        ents = live(sorted(ids_shown(cards) | {op["lexeme"] for op in ops if op["op"] == "add_sense"}
                           | {c.key.split("-")[0] for c in cards if "-" in c.key}))
        if state != "posted":
            problems += [f"Edit {i}: {why}" for i, op in enumerate(ops, 1) if (why := A.precheck(op, {}))]
    except OSError as x:
        problems.append(f"Wikidata could not be read ({x}), so this is not checked against it. Reload in a minute")
        if not cards:
            cards = build(proposal, lambda ids: {})
    seen: dict = {}
    zobjects = [json.loads(specs[op["spec"]]) for op in ops if op["op"] == "create_zobject" and op["spec"] in specs]
    names = [title_of(c, ents) for c in cards] + [z["label"] for z in zobjects if zobject_specs.kind(z) == "function"]
    title = heading(names) or slug.replace("-", " ").capitalize()
    code = code_of(proposal) if not problems and ops else ""
    asks = "".join(f"<li>{prose(q)}</li>" for q in proposal.get("open_questions") or [])
    later = "".join(f"<li>{prose(q if isinstance(q, str) else json.dumps(q, ensure_ascii=False))}</li>"
                    for q in proposal.get("related_followups") or [])
    try:
        zhtml = objects_html(objects_of(proposal, specs), nonce, blocks) if zobjects else ""
    except (ValueError, KeyError) as x:
        zhtml = f'<p class="note bad">The Wikifunctions objects could not be built: {escape(str(x))}</p>'
    history = "".join(f"<li>{escape(summary(proposal, op, specs))}</li>" for op in ops
                      if op["op"] in A.OPS and (op["op"] != "create_zobject" or op["spec"] in specs))
    if problems:
        bar = "<p><strong>Not ready to post.</strong> See the note above.</p>"
    elif state == "posted":
        bar = f"<p><strong>Posted</strong> {escape((proposal.get('posted') or {}).get('posted_at', '')[:10])}</p>"
    elif ops:
        bar = (f"<p>Review code <code id=code>{code}</code><br><small>Nothing posts from this page. To approve, paste the "
               f'approval in the chat.</small></p><button id="copy" data-text="{escape(f"Post {slug}, review code {code}")}">Copy approval</button>')
    else:
        bar = "<p>Notes only. There is nothing to post.</p>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{escape(title)} – review</title><style nonce="{nonce}">{(HERE / "review.css").read_text()}</style></head>
<body data-slug="{escape(slug)}" data-code="{code_safe(proposal)}"><nav aria-label="Proposals">{rail(rows, slug)}</nav>
<main><div class="top"><h1>{escape(title)}</h1><p>{escape(lede(cards, zobjects, ents, state == "posted"))}</p></div>
<p id="stale" role="status" hidden>This proposal has changed since you opened it. <a href="">Reload</a></p>
{f'<section class="problem"><h2>Not ready to post</h2><ul>{"".join(f"<li>{escape(p)}</li>" for p in problems)}</ul></section>' if problems else ""}
<div class="cols{' wide' if zobjects else ''}"><div class="what">{"".join(card_html(c, ents, seen, state == "posted") for c in cards)}{zhtml}</div>
<aside>{f"<section class=asks><h2>Open questions</h2><ul>{asks}</ul></section>" if asks else ""}
<section><h2>Why, and the evidence</h2><p>{prose(str(proposal.get("rationale") or "None given."))}</p></section>
{f"<section><h2>For later, not in this post</h2><ul>{later}</ul></section>" if later else ""}
{f"<section><h2>In the public edit history</h2><ol>{history}</ol></section>" if history else ""}</aside></div>
<footer>{bar}</footer></main><script nonce="{nonce}">{(HERE / "review.js").read_text()}</script></body></html>"""


def code_safe(proposal: dict) -> str:
    """The code for noticing a change, on a page that shows none too."""
    try:
        return code_of(proposal)
    except (FileNotFoundError, ValueError, KeyError):
        return ""
