// Runs the generated page's JavaScript search engine under Node, without a browser, and prints what it finds.
// Used only by test_js_runtime.py.  stdin: {"page": path of index.html, "dataDir": folder of <CC>.json files,
// "cc": "PK", "queries": [...]}.  stdout: one JSON document {"results": [...]}.
// Instead of "queries", "texts": [...] gives {"points": [asPoints(text), ...]} and "render": [{res, info, pending}, ...]
// gives {"html": [[keyHtml, infoHtml], ...]} (the drug-information cards), with no country loaded.
// The DOM is a stand-in that accepts everything; fetch() only reads <CC>.json from dataDir (no network).
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATUS = ["in_stock", "out_of_stock", "listed"];

function stub() {
  const fn = function () { return stub(); };
  return new Proxy(fn, {
    get(_t, prop) {
      if (typeof prop === "symbol" || prop === "then") return undefined;
      if (prop === "style") return {};
      if (prop === "classList") return { add() {}, remove() {}, toggle() {}, contains() { return false; } };
      if (prop === "value" || prop === "textContent" || prop === "innerHTML" || prop === "placeholder") return "";
      return stub();
    },
    set() { return true; },
    apply() { return stub(); },
  });
}

class Storage {
  getItem() { return null; }
  setItem() {}
  removeItem() {}
}

function makeSandbox(dataDir) {
  const sb = {
    document: { getElementById: () => stub(), addEventListener() {}, documentElement: stub() },
    localStorage: new Storage(),
    fetch(url) {
      const m = /^data\/([A-Z]{2})\.json$/.exec(String(url));
      if (!m) return Promise.reject(new Error("network blocked: " + url));
      return new Promise((resolve, reject) => fs.readFile(path.join(dataDir, m[1] + ".json"), "utf8", (err, text) =>
        err ? reject(err) : resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(text)) })));
    },
    scrollTo() {},
    setTimeout, clearTimeout, console,
  };
  sb.window = sb;
  return sb;
}

const row = (b) => [b.brand, b.mfr, b.pack, b.str, b.form, b.price, b.rel, b.route, STATUS[b.st], b.pf, b.up, b.units];
const rows = (l) => (l === null || l === undefined ? null : l.map(row));

function project(r) {
  if (!r) return null;
  const o = r.orig;
  return {
    generic: r.generic, gkey: r.gkey,
    original: o ? { brand: o.brand, gkey: o.gkey, form: o.form, release: o.rel, route: o.route, strength: o.str } : null,
    original_price: r.op, form: r.form, release: r.rel, route: r.route, salt: r.salt, strength: r.strength,
    total_brands: r.total, compared: r.compared, has_prices: r.hp, price_min: r.min, price_max: r.max,
    cheapest: r.cheapest ? row(r.cheapest) : null,
    saving_basis: r.basis, saving: r.save, saving_pct: r.pct, saving_per_unit: r.spu, saving_unit: r.saveUnit,
    saving_units: r.saveUnits, no_saving_reason: r.reason, comparable_hidden: r.compHidden,
    strength_fallback: r.stFallback, oos_hidden: r.oosHidden, all_out_of_stock: r.allOos, all_listed: r.allListed,
    release_notice: r.notice, brands: rows(r.brands), exact: rows(r.exact), comparable: rows(r.comp),
  };
}

async function main(input) {
  const html = fs.readFileSync(input.page, "utf8");
  const blocks = [];
  const re = /<script[^>]*>([\s\S]*?)<\/script>/g;
  let m;
  while ((m = re.exec(html))) blocks.push(m[1]);
  const engine = blocks.find((b) => b.includes("window.AltMed="));
  if (!engine) throw new Error("no engine script in the page");
  const sb = makeSandbox(input.dataDir);
  const ctx = vm.createContext(sb);
  vm.runInContext(blocks[0], ctx);        // country list globals
  vm.runInContext(engine, ctx);           // the engine (the profile script is not needed)
  const A = sb.AltMed;
  await A.ready();
  if (input.texts) { process.stdout.write(JSON.stringify({ points: input.texts.map((t) => A.asPoints(t)) })); return; }
  if (input.render) {
    const html = input.render.map((x) => [A.keyHtml(x.res, x.info), A.infoHtml(x.res, x.info, !!x.pending)]);
    process.stdout.write(JSON.stringify({ html }));
    return;
  }
  await A.setCountry(input.cc);
  if (!A.db() || A.db().cc !== input.cc) throw new Error("country not loaded: " + input.cc);
  const results = input.queries.map((q) => {
    const match = A.match(q);
    const res = A.search(q);
    return { q, match, result: project(res), suggestions: res ? [] : A.suggestions(q, 5) };
  });
  process.stdout.write(JSON.stringify({ results }));
}

let raw = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (c) => { raw += c; });
process.stdin.on("end", () => {
  main(JSON.parse(raw)).catch((e) => { process.stderr.write(String(e && e.stack || e) + "\n"); process.exitCode = 1; });
});
