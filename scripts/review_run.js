// Running a proposal's Wikifunctions objects before any of them exists.
//
// A new function has no ID and nothing saved, so a call to it is replaced by its
// proposed composition with the call's own arguments put in: what is sent is
// made only of functions already on the wiki. No page, no Blockly: tested by
// tests/test_review.py through node.

export const isCall = (e) => e && typeof e === "object" && !Array.isArray(e) && e.Z1K1 === "Z7";
export const scalar = (v) => (v && typeof v === "object" ? v.Z6K1 ?? v.Z9K1 ?? v.Z18K1 : v);
export const target = (call) => scalar(call.Z7K1);

// The objects with IDs that look like IDs in place of `{NEW_FN}` and of the wiki's own `Z0`.
export function standIns(objects) {
  const ids = new Map(objects.filter((o) => o.id).map((o, i) => [o.id, `Z9999${String(i + 1).padStart(4, "0")}`]));
  return objects.map((o) => {
    let text = JSON.stringify(o.object);
    for (const [name, zid] of ids) text = text.replaceAll(`{${name}}`, zid);
    if (ids.has(o.id)) text = text.replace(/"Z0(K\d+)?"/g, (_, k) => `"${ids.get(o.id)}${k ?? ""}"`);
    const z2 = JSON.parse(text);
    return { ...o, zid: ids.get(o.id), z2, value: z2.Z2K2, of: scalar(z2.Z2K2.Z14K1 ?? z2.Z2K2.Z20K1) };
  });
}

const each = (e, f) => (Array.isArray(e) ? e.map(f)
  : e && typeof e === "object" ? Object.fromEntries(Object.entries(e).map(([k, v]) => [k, f(v)])) : e);

// A composition with its inputs put in.
export function bind(expr, args) {
  if (expr && typeof expr === "object" && expr.Z1K1 === "Z18") {
    const key = scalar(expr.Z18K1);
    if (!(key in args)) throw new Error(`No value for the input ${key}`);
    return args[key];
  }
  return each(expr, (e) => bind(e, args));
}

// Every call to a function in `bodies` (ID to composition) replaced by what it would compute.
export function expand(expr, bodies, depth = 0) {
  if (depth > 40) throw new Error("It calls itself, so it cannot be run before it is posted");
  if (isCall(expr) && bodies.has(target(expr))) {
    const { Z1K1, Z7K1, ...args } = expr;
    return expand(bind(bodies.get(target(expr)), args), bodies, depth + 1);
  }
  return each(expr, (e) => expand(e, bodies, depth + 1));
}

// A test as one call: the check, with the call it checks as its first argument.
export function testCall(test) {
  const check = test.Z20K3, zid = target(check);
  return { Z1K1: "Z7", Z7K1: zid, [`${zid}K1`]: test.Z20K2, ...Object.fromEntries(
    Object.entries(check).filter(([k]) => k !== "Z1K1" && k !== "Z7K1")) };
}

// The text a person would type for an argument, or "" when it is not a plain value.
export function typed(e) {
  if (typeof e === "string") return e;
  if (!e || typeof e !== "object") return "";
  if (isCall(e)) return ["Z20915", "Z6821", "Z6822"].includes(target(e)) ? typed(e[`${target(e)}K1`]) : "";
  if (e.Z1K1 === "Z16683") return (scalar(e.Z16683K1?.Z16659K1) === "Z16662" ? "-" : "") + typed(e.Z16683K2);
  return ["Z6", "Z6091", "Z6092", "Z13518", "Z40"].includes(e.Z1K1) ? String(scalar(e[`${e.Z1K1}K1`]) ?? "") : "";
}

// Whether two objects say the same, however their keys are ordered and their true and false are written.
export function alike(a, b) {
  const flat = (e) => (Array.isArray(e) ? e.map(flat) : !e || typeof e !== "object" ? e
    : e.Z1K1 === "Z40" ? scalar(e.Z40K1) : Object.keys(e).sort().map((k) => [k, flat(e[k])]));
  return JSON.stringify(flat(a)) === JSON.stringify(flat(b));
}

// What each function is given that it does not take, or lacks. The first argument of a test's check is the result.
export function misfits(expr, signatures, out = []) {
  if (isCall(expr) && signatures.get(target(expr))) {
    const sig = signatures.get(target(expr)), given = Object.keys(expr).filter((k) => k !== "Z1K1" && k !== "Z7K1");
    for (const k of given) if (!sig.args.some((a) => a.key === k)) out.push(`${sig.label} has no input ${k}`);
    for (const a of sig.args) if (!given.includes(a.key)) out.push(`${sig.label} is not given its input “${a.label}”`);
  }
  if (expr && typeof expr === "object") Object.values(expr).forEach((v) => misfits(v, signatures, out));
  return out;
}
