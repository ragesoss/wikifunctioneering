// A proposal's Wikifunctions objects drawn as blocks and run, with nothing saved.
// The blocks, their labels and the calls to Wikifunctions are zblocks' own.

import { registerAllBlocks, registerFunctionBlock } from "/zblocks/js/blocks.js";
import { fetchFunctionSignatures, parseZ8ToSignature } from "/zblocks/js/catalog.js";
import { FUNCTIONS } from "/zblocks/js/functions.js";
import { initI18n } from "/zblocks/js/i18n.js";
import { emitBlock } from "/zblocks/js/emitter.js";
import { collectFunctionZids, exprToBlockSpec } from "/zblocks/js/importer.js";
import { decodeFloat64, decodeInteger } from "/zblocks/js/numeric.js";
import { initPeek, openPeek } from "/zblocks/js/peek.js";
import { callApi, encodeInput, interpretResult, placeholderForType } from "/zblocks/js/runner.js";
import { ARG_REF_META, setShell } from "/zblocks/js/shell.js";
import { typeLabel } from "/zblocks/js/type_labels.js";
import { alike, bind, expand, isCall, misfits, scalar, standIns, target, testCall, typed } from "/review_run.js";

const host = document.getElementById("blocks");
const objects = standIns(JSON.parse(document.getElementById("zobjects").textContent));
const signatures = new Map(), bodies = new Map(), isNew = new Set(objects.map((o) => o.zid));

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k.startsWith("on") ? node.addEventListener(k.slice(2), v) : v != null && node.setAttribute(k, v);
  node.append(...children.filter((c) => c != null));
  return node;
}
const nameOf = (zid) => signatures.get(zid)?.label ?? typeLabel(zid);

// ── Values ─────────────────────────────────────────────────────────
function show(v) {
  if (typeof v === "string") return /^Z\d+$/.test(v) ? typeLabel(v, { withZid: true }) : `“${v}”`;
  if (Array.isArray(v)) return `[${v.slice(1).map(show).join(", ")}]`;
  const t = scalar(v?.Z1K1);
  if (t === "Z6") return `“${v.Z6K1}”`;
  if (t === "Z40") return scalar(v.Z40K1) === "Z41" ? "true" : "false";
  if (t === "Z20838") return String(decodeFloat64(v)).replace("-", "−");
  if (t === "Z16683") return String(decodeInteger(v)).replace("-", "−");
  if (t === "Z11") return `“${scalar(v.Z11K2)}”`;
  if (["Z13518", "Z6091", "Z6092", "Z6095", "Z6096"].includes(t)) return String(scalar(v[`${t}K1`]));
  return typeof t === "string" ? typeLabel(t, { withZid: true }) : "a value";
}

// What a person would type for it: a number for a Float64, which `typed` leaves to zblocks.
const plain = (e) => (e?.Z1K1 === "Z20838" ? String(decodeFloat64(e)) : typed(e));

// ── Calls: one answer kept for each, two asked for at a time ───────
// Wikifunctions answers about six new calls a minute from a visitor who is not signed in (measured 2026-12-24).
// Past that it says 429, and every call here waits together until it answers again.
const answers = new Map(), waiting = [];
const slow = el("p", { class: "slow", role: "status" });
let busy = 0, calm = 0;
function next() {
  if (busy >= 2 || !waiting.length) return;
  const { call, done } = waiting.shift();
  busy += 1;
  patiently(call).then((r) => { busy -= 1; done(r); next(); });
}
async function askOnce(call) {
  try {
    const z22 = await callApi(call);
    if (z22?.Z22K1 !== "Z24") return { ok: true, value: z22.Z22K1, text: show(z22.Z22K1) };
    const e = await interpretResult(z22);
    return { ok: false, why: [e.errorTitle ?? e.errorType, e.errorMessage].filter(Boolean).join(": ").replace(/\s+/g, " ").slice(0, 400) };
  } catch (e) { return { ok: false, why: e.message }; }
}
async function patiently(call) {
  for (let tries = 0; tries < 10; tries += 1) {
    if (calm > Date.now()) await new Promise((r) => setTimeout(r, calm - Date.now()));
    const r = await askOnce(call);
    if (r.ok || !/^HTTP (429|503)|status (429|503)/.test(r.why)) { slow.textContent = ""; return r; }
    calm = Date.now() + 8000;
    slow.textContent = "Waiting for Wikifunctions, which takes about six new calls a minute. This will carry on by itself.";
  }
  slow.textContent = "";
  return { ok: false, why: "Wikifunctions is busy. Run it again in a minute" };
}
function run(expr) {
  let call;
  try { call = expand(expr, bodies); } catch (e) { return Promise.resolve({ ok: false, why: e.message }); }
  const key = JSON.stringify(call);
  if (!answers.has(key)) {
    answers.set(key, new Promise((done) => { waiting.push({ call, done }); next(); }).then((r) => {
      if (!r.ok) answers.delete(key);  // so that running it again asks again
      return r;
    }));
  }
  return answers.get(key);
}

// ── Blocks ─────────────────────────────────────────────────────────
const once = new Set();
function define(def) {
  if (!once.has(def.type)) Blockly.common.defineBlocksWithJsonArray([def]);
  once.add(def.type);
  return def.type;
}

// zblocks' importer reads the parts; the walk is here because it folds "string to float64" of a number into
// the number, and a reviewer has to see the call that would be saved.
function spec(expr, at) {
  const id = `b${at.size}`;
  at.set(id, expr);
  if (Array.isArray(expr)) {
    const items = expr.slice(1), type = define({ type: `rv_list_${items.length}`, message0: `list, ${items.length} long`, output: null,
      colour: 260, ...Object.fromEntries(items.flatMap((_, i) => [[`message${i + 1}`, "%1"],
        [`args${i + 1}`, [{ type: "input_value", name: `I${i}`, align: "RIGHT" }]]])) });
    return { type, id, inputs: Object.fromEntries(items.map((x, i) => [`I${i}`, { block: spec(x, at) }])) };
  }
  const sig = isCall(expr) && signatures.get(target(expr));
  if (sig) {
    return { type: `wf_${sig.zid}`, id, inputs: Object.fromEntries(sig.args.filter((a) => a.key in expr)
      .map((a) => [a.key, { block: spec(expr[a.key], at) }])) };
  }
  if (isCall(expr)) {  // drawn with all it is given, so that a wrong ID hides nothing
    const keys = Object.keys(expr).filter((k) => k !== "Z1K1" && k !== "Z7K1"), name = String(target(expr));
    const type = define({ type: `rv_call_${name}_${keys.join("_")}`, message0: "%1", colour: 0, output: null,
      args0: [{ type: "field_label", name: "TEXT", text: `${name}, which is not a function on Wikifunctions` }],
      ...Object.fromEntries(keys.flatMap((k, i) => [[`message${i + 1}`, "%1 %2"],
        [`args${i + 1}`, [{ type: "field_label", text: k }, { type: "input_value", name: k, align: "RIGHT" }]]])) });
    return { type, id, inputs: Object.fromEntries(keys.map((k) => [k, { block: spec(expr[k], at) }])) };
  }
  const drawn = exprToBlockSpec(expr);
  if (typeof drawn !== "string") return { ...drawn, id };
  const text = JSON.stringify(expr);
  return { type: define({ type: "rv_raw", message0: "%1", args0: [{ type: "field_label", name: "TEXT", text: "" }], output: null,
    colour: 0 }), id, fields: { TEXT: text } };
}

class Drawing {
  // `shell`: the function the blocks belong to. zblocks holds one at a time, so it is set again for each drawing.
  constructor(expr, { frame = null, label, shell = null }) {
    this.at = new Map();
    if (shell) setShell(shell);
    const root = spec(expr, this.at);
    this.canvas = el("div", { class: "canvas" });
    this.node = el("div", { class: "drawing", role: "img", "aria-label": label, tabindex: "0" }, this.canvas);
    this.load = () => {
      if (shell) setShell(shell);
      this.ws = Blockly.inject(this.canvas, { readOnly: true, renderer: "zelos", sounds: false, theme,
        move: { scrollbars: false, drag: false, wheel: false }, zoom: { startScale: 0.8, controls: false, wheel: false } });
      Blockly.serialization.workspaces.load({ blocks: { blocks: [frame
        ? { type: "wf_shell_def", inputs: { BODY: { block: root } } } : root] } }, this.ws);
      for (const b of this.ws.getAllBlocks(false)) {
        const zid = b.type.slice(3);
        if (isNew.has(zid)) b.setColour(45);
        if (isNew.has(zid)) b.inputList[0].fieldRow[0].setValue(`${nameOf(zid)} · new → ${typeLabel(signatures.get(zid).output)}`);
        for (const input of b.inputList) if (input.connection?.targetBlock()?.isShadow()) input.connection.setShadowState(null);
      }
      if (frame) {
        const def = this.ws.getTopBlocks(false)[0];
        for (const [k, v] of Object.entries(frame)) def.setFieldValue(v, k);
        def.inputList.find((i) => i.fieldRow.includes(def.getField("SOURCE"))).fieldRow[0].setValue("implementation");
      }
      // Read back from the blocks, it has to be what would be sent. Kinds of block zblocks cannot write are not compared.
      let back = expr;
      try { back = emitBlock(this.ws.getBlockById("b0")); } catch { /* drawn by the page's own blocks */ }
      if (!alike(back, expr)) throw new Error(`${label} would not match what is sent`);
      // Blockly hears no clicks on blocks that cannot be moved.
      this.canvas.addEventListener("click", (e) => {
        const drawn = e.target.closest("[data-id]"), zid = drawn && this.ws.getBlockById(drawn.dataset.id)?.type.slice(3);
        if (/^Z\d+$/.test(zid ?? "") && !isNew.has(zid)) openPeek({ zid, anchorRect: drawn.getBoundingClientRect() });
      });
      this.fit();
      new ResizeObserver(() => this.fit()).observe(this.node);
    };
  }
  fit() {
    this.ws.render?.();
    const wide = this.node.clientWidth - 24;
    let box = this.ws.getBlocksBoundingBox();
    const scale = Math.max(0.6, Math.min(1, wide / (box.right - box.left)));
    this.ws.setScale(scale);
    this.canvas.style.width = `${Math.max(wide, (box.right - box.left) * scale + 4)}px`;
    this.canvas.style.height = `${(box.bottom - box.top) * scale + 4}px`;
    Blockly.svgResize(this.ws);
    this.ws.translate(2 - box.left * scale, 2 - box.top * scale);
  }
  // A value on a block, beside its name; null takes it off.
  mark(id, text) {
    const row = this.ws.getBlockById(id).inputList[0];
    row.removeField("LIVE", true);
    if (text != null) row.appendField(new Blockly.FieldLabel(`= ${text.length > 60 ? `${text.slice(0, 59)}…` : text}`, "live"), "LIVE");
  }
}

let theme;
function makeTheme() {
  theme = Blockly.Theme.defineTheme("review", { name: "review", base: Blockly.Themes.Classic,
    componentStyles: { workspaceBackgroundColour: "transparent" } });
}

// ── The page ───────────────────────────────────────────────────────
const outcome = (r) => (r.ok ? r.text : r.why);

function functionCard(fn, comp, tests) {
  const sig = signatures.get(fn.zid ?? comp.of), args = sig.args;
  const result = el("output", { class: "result", "aria-live": "polite" });
  const sample = tests.find((t) => target(t.value.Z20K2) === sig.zid)?.value.Z20K2 ?? {};
  const inputs = args.map((a) => el("input", { type: "text", spellcheck: "false", autocomplete: "off", value: plain(sample[a.key]),
    placeholder: placeholderForType(a.type), oninput: () => fresh() }));
  const shell = { zid: sig.zid, outputType: sig.output, args: args.map(({ label, type }) => ({ label, type })), label: sig.label };
  const drawing = comp && new Drawing(comp.value.Z14K2, { shell, label: `The composition of ${sig.label}, as blocks`,
    frame: { ZID: isNew.has(sig.zid) ? "new" : sig.zid, SOURCE: comp.label } });
  const refs = drawing ? [...drawing.at].filter(([, e]) => e?.Z1K1 === "Z18").map(([id, e]) => [id, args.findIndex((a) => a.key === scalar(e.Z18K1))]) : [];
  const calls = drawing ? [...drawing.at].filter(([, e]) => isCall(e)) : [];
  let turn = 0;
  function fresh() {
    turn += 1;
    result.replaceChildren();
    for (const [id] of calls) drawing.mark(id, null);
    for (const [id, i] of refs) drawing.mark(id, inputs[i].value.trim() || null);
    drawing.fit();
  }
  async function go(event) {
    event?.preventDefault();
    fresh();
    const mine = turn;
    let given;
    try { given = Object.fromEntries(args.map((a, i) => [a.key, encodeInput(inputs[i].value, a.type, a.label)])); }
    catch (e) { result.replaceChildren(el("b", { class: "bad" }, e.message)); return; }
    result.replaceChildren("Running on Wikifunctions…");
    await Promise.all(calls.map(async ([id, expr], i) => {
      const r = await run(bind(expr, given));
      if (mine !== turn) return;
      drawing.mark(id, r.ok ? r.text : "error");
      drawing.fit();
      if (i) return;
      const got = r.ok && scalar(r.value?.Z1K1);
      result.replaceChildren(el("b", { class: r.ok ? "" : "bad" }, outcome(r)),
        ...(typeof got === "string" && sig.output !== "Z1" && typeof sig.output === "string" && got !== sig.output
          ? [el("span", { class: "bad" }, ` This is a ${typeLabel(got)}, but the function says it returns ${typeLabel(sig.output)}.`)] : []));
    }));
  }
  const about = scalar(fn.z2?.Z2K5?.Z12K1?.[1]?.Z11K2);
  const card = el("article", { class: "card" },
    el("header", {}, el("h2", {}, sig.label), el("p", {}, el("b", { class: "tag" }, fn.zid ? "New function" : "New implementation"),
      fn.zid && comp ? " and its implementation" : ""), about ? el("p", {}, about) : null),
    comp ? el("form", { class: "try", onsubmit: go }, ...args.map((a, i) => el("label", {}, el("span", {}, a.label, " ",
      el("small", {}, typeLabel(a.type))), inputs[i])), el("button", {}, "Run"), result)
      : el("p", { class: "note" }, "No implementation is proposed, so there is nothing to run."),
    drawing?.node, comp ? usedList(comp.value.Z14K2) : null);
  return { card, ready: () => { drawing?.load(); if (drawing) fresh(); } };
}

function usedList(expr) {
  const zids = new Set();
  collectFunctionZids(expr, zids);
  return el("p", { class: "note" }, "Made of ", ...[...zids].filter((z) => !isNew.has(z)).flatMap((zid, i) => [i ? ", " : "",
    el("button", { type: "button", class: "peek", onclick: (e) => openPeek({ zid, anchorRect: e.target.getBoundingClientRect() }) }, nameOf(zid)),
    " ", el("a", { href: `https://www.wikifunctions.org/wiki/${zid}`, target: "_blank", rel: "noopener" }, zid)]),
    ". Select a name or a block to see inside it.");
}

function testsCard(tests, of) {
  const total = el("p", { "aria-live": "polite" }, el("b", { class: "tag" }, tests.length > 1 ? `${tests.length} new tests` : "New test"));
  const rows = tests.map((t) => {
    const expr = testCall(t.value), state = el("b", { class: "state" }, "Not run"), note = el("p", { class: "note bad" });
    const drawing = new Drawing(expr, { label: `The test “${t.label}”, as blocks` });
    const [root, inner] = [expr, t.value.Z20K2].map((e) => [...drawing.at].find(([, x]) => x === e)[0]);
    async function go() {
      state.className = "state"; state.textContent = "Running…"; note.textContent = "";
      for (const id of [root, inner]) drawing.mark(id, null);
      const passed = await run(expr), ok = passed.ok && show(passed.value) === "true";
      const got = ok ? null : await run(t.value.Z20K2);  // what it gave instead
      state.className = `state ${ok ? "pass" : "fail"}`; state.textContent = ok ? "Passes" : passed.ok ? "Fails" : "Error";
      drawing.mark(root, passed.ok ? passed.text : "error"); drawing.mark(inner, got && (got.ok ? got.text : "error"));
      drawing.fit();
      note.textContent = [...new Set([passed, got].filter((r) => r && !r.ok).map((r) => r.why))].join(" ");
      return ok;
    }
    return { go, ready: () => drawing.load(), node: el("section", { class: "test" }, el("div", { class: "head" }, el("h3", {}, t.label), state), note, drawing.node) };
  });
  const button = el("button", { type: "button", onclick: async () => {
    button.disabled = true;
    const passed = (await Promise.all(rows.map((r) => r.go()))).filter(Boolean).length;
    total.replaceChildren(el("b", { class: passed === rows.length ? "tag quiet" : "bad" }, `${passed} of ${rows.length} pass`));
    button.disabled = false;
  } }, rows.length > 1 ? "Run all tests" : "Run the test");
  return { card: el("article", { class: "card" }, el("header", { class: "head" }, el("div", {}, el("h2", {}, `Tests of ${of}`), total), button),
    ...rows.map((r) => r.node)), ready: () => rows.forEach((r) => r.ready()) };
}

async function start() {
  await initI18n("en");
  makeTheme();
  registerAllBlocks();
  initPeek();
  const wanted = new Set();
  for (const o of objects) {
    collectFunctionZids(o.value, wanted);
    if (o.of) wanted.add(o.of);
    if (o.kind === "function") signatures.set(o.zid, parseZ8ToSignature(o.z2));
    if (o.kind === "composition") bodies.set(o.of, o.value.Z14K2);
  }
  // Names and inputs come from the wiki, not from the draft, so a wrong ID shows as what it really is.
  const live = await fetchFunctionSignatures([...wanted].filter((z) => !signatures.has(z)));
  for (const [zid, sig] of Object.entries(live)) signatures.set(zid, { ...sig, category: FUNCTIONS.find((f) => f.zid === zid)?.category ?? sig.category });
  for (const sig of signatures.values()) {
    delete Blockly.Blocks[`wf_${sig.zid}`];  // drawn afresh under the wiki's own names
    registerFunctionBlock(sig);
  }

  const checked = (zid) => {  // a function's tests, straight after it
    const own = objects.filter((o) => o.kind === "tester" && o.of === zid);
    if (own.length) cards.push(testsCard(own, nameOf(zid)));
  };
  const functions = objects.filter((o) => o.kind === "function"), comps = objects.filter((o) => o.kind === "composition");
  const tests = objects.filter((o) => o.kind === "tester"), cards = [];
  for (const fn of functions) {
    const own = comps.filter((c) => c.of === fn.zid);
    for (const c of own.length ? own : [null]) cards.push(functionCard(fn, c, tests.filter((t) => t.of === fn.zid)));
    checked(fn.zid);
  }
  for (const c of comps.filter((c) => !functions.some((f) => f.zid === c.of))) cards.push(functionCard({}, c, tests.filter((t) => t.of === c.of)));
  for (const zid of new Set(tests.map((t) => t.of).filter((z) => !functions.some((f) => f.zid === z)))) checked(zid);
  const wrong = [...wanted].filter((z) => !signatures.has(z)).map((z) => `${z} is not a function on Wikifunctions`)
    .concat(...comps.map((c) => misfits(c.value.Z14K2, signatures)), ...tests.map((t) => misfits(testCall(t.value), signatures)));
  if (wrong.length) host.append(el("section", { class: "problem" }, el("h2", {}, "Check these"), el("ul", {}, ...[...new Set(wrong)].map((w) => el("li", {}, w)))));
  host.append(slow, ...cards.map((c) => c.card));
  host.hidden = false;
  cards.forEach((c) => c.ready());
  for (const d of document.querySelectorAll("details.exact")) d.open = false;
}

start().catch((e) => {
  console.error(e);
  host.replaceChildren(el("p", { class: "note bad" }, `The blocks could not be drawn (${e.message}). The proposal is below as text.`));
  host.hidden = false;
});
