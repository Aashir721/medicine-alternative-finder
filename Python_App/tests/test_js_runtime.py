"""Runs the generated JavaScript search engine (Android_App/android_app/www) under Node and checks that it gives the
same answers as the Python engine (main.py). Skipped when Node or the generated page is not available. No network."""
import html
import html.parser
import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import fixtures  # noqa: F401  (sets sys.path)
import app as webapp
import gen_apk
from drug_knowledge import normalize_generic
from fixtures import fixture_finder, points_corpus, real_finder, row
from flask import render_template
from main import INFO_TEXT, SAFETY_NOTE, as_points, info_view

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "js_engine_harness.js")
WWW = os.path.join(gen_apk.ANDROID, "www")
PAGE = os.path.join(WWW, "index.html")
DEFAULT_NODE = r"C:\Program Files\nodejs\node.exe"
TIMEOUT = 180


def find_node():
    """Path of node: the NODE environment variable, then PATH, then the usual Windows install; None if absent."""
    env = os.environ.get("NODE")
    if env and os.path.isfile(env):
        return env
    return shutil.which("node") or (DEFAULT_NODE if os.path.isfile(DEFAULT_NODE) else None)


NODE = find_node()
SKIP = None if NODE and os.path.isfile(PAGE) else "Node.js or the generated page (Android_App/.../www/index.html) not found"

# README / gen_apk examples are added from gen_apk.EXAMPLES; the names below are real entries of the data sets.
COMMON = ["panadoll", "augmentn", "paracetamol", "metformin", "zzqqxx", "pa", "ib", "metoprolol succinate",
          "metoprolol tartrate", "diclofenac potassium", "Napa Extend"]
EXTRA = {
    "PK": ["Glucophage XR", "Glucophage", "Epilim EC 200mg", "Epilim", "Otoflox", "Tobradex", "Vigamox", "Panadol",
           "Panadol 500mg", "Novidat 500mg", "Novidat", "Dolo 650", "ciprofloxacin 500", "calpol syrup"],
    "IN": ["Glycomet SR 500", "Glycomet", "Dolo", "Dolo 650", "Pan 40", "Crocin 500", "Lopressor"],
    "BD": ["Napa", "Napa Extra", "Seclo", "Ace plus", "Maxima"],
    "US": ["Tylenol", "Tylenol 8HR", "Toprol XL", "Lopressor", "Visine", "Lotemax", "Advil", "Lipitor"],
    "CA": ["Tylenol", "Tylenol Arthritis", "Voltaren", "Systane", "Lipitor", "Advil"],
}
ROW_FIELDS = ("brand", "manufacturer", "pack_size", "strength", "form", "price", "release", "route", "status",
              "price_flag", "unit_price", "units")


def py_row(b):
    return [b["brand"], b["manufacturer"], b["pack_size"], b["strength"], b["form"], b["price"] or None, b["release"],
            b["route"], b["status"], bool(b["price_flag"]), b["unit_price"], b["units"] or None]


def js_row(r):
    r = list(r)
    r[11] = r[11] or None
    return r


def py_rows(lst):
    return None if lst is None else [py_row(b) for b in lst]


def py_project(res):
    """The Python result in the shape tests/js_engine_harness.js prints."""
    if res is None:
        return None
    o = res["original"]
    return {
        "generic": res["generic"],
        "original": {"brand": o["brand"], "gkey": normalize_generic(o["generic"]), "form": o["form"],
                     "release": o["release"], "route": o["route"], "strength": o["strength"]} if o else None,
        "original_price": res["original_price"], "form": res["form"], "release": res["release"],
        "route": res["route"], "salt": res["salt"], "strength": res["strength"], "total_brands": res["total_brands"],
        "compared": res["compared"], "has_prices": res["has_prices"], "price_min": res["price_min"],
        "price_max": res["price_max"], "cheapest": py_row(res["cheapest"]) if res["cheapest"] else None,
        "saving_basis": res["saving_basis"], "saving": res["saving"], "saving_pct": res["saving_pct"],
        "saving_per_unit": res["saving_per_unit"], "saving_unit": res["saving_unit"],
        "saving_units": res["saving_units"], "no_saving_reason": res["no_saving_reason"],
        "comparable_hidden": res["comparable_hidden"], "strength_fallback": res["strength_fallback"],
        "oos_hidden": res["oos_hidden"], "all_out_of_stock": res["all_out_of_stock"],
        "all_listed": res["all_listed"], "release_notice": res["release_notice"],
        "brands": py_rows(res["brands"]), "exact": py_rows(res["exact"]), "comparable": py_rows(res["comparable"]),
    }


def js_project(r):
    if r is None:
        return None
    r = dict(r)
    r.pop("gkey", None)
    for k in ("cheapest",):
        r[k] = js_row(r[k]) if r[k] else None
    for k in ("brands", "exact", "comparable"):
        r[k] = None if r[k] is None else [js_row(x) for x in r[k]]
    return r


def differences(a, b, path=""):
    """Paths where two JSON-like values differ (numbers within 1e-6)."""
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}[{i}]")]
    if isinstance(a, dict) and isinstance(b, dict):
        out = [f"{path}: keys {sorted(set(a) ^ set(b))}"] if set(a) != set(b) else []
        return out + [d for k in a if k in b for d in differences(a[k], b[k], f"{path}.{k}")]
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) \
            and not isinstance(b, bool):
        return [] if math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6) else [f"{path}: {a!r} != {b!r}"]
    return [] if a == b and type(a) is type(b) else [f"{path}: {a!r} != {b!r}"]


def run_js(page, data_dir, cc, queries):
    payload = json.dumps({"page": page, "dataDir": data_dir, "cc": cc, "queries": queries})
    proc = subprocess.run([NODE, HARNESS], input=payload, capture_output=True, text=True, encoding="utf-8",
                          timeout=TIMEOUT)
    if proc.returncode != 0:
        raise AssertionError(f"node failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return json.loads(proc.stdout)["results"]


def sample_queries(mf):
    names, gens = mf.all_names, mf.all_generics
    return names[::max(1, len(names) // 40)][:40] + gens[::max(1, len(gens) // 10)][:10]


class Checker:
    def check(self, mf, page, data_dir, cc, queries):
        results = run_js(page, data_dir, cc, queries)
        self.assertEqual([r["q"] for r in results], queries)
        for r in results:
            q = r["q"]
            with self.subTest(cc=cc, query=q):
                py_match = mf.match(q)
                self.assertEqual(r["match"], list(py_match) if py_match else None, "match kind/key")
                py = py_project(mf.search(q, fetch_info=False))
                for d in differences(py, js_project(r["result"])):
                    self.fail(f"{cc} {q!r}{d}")
                if py is None:
                    self.assertEqual(r["suggestions"], mf.suggestions(q, 5), "suggestions")
        return len(results)


@unittest.skipIf(SKIP, SKIP or "")
class JsMatchesPython(Checker, unittest.TestCase):
    """The JS engine of the Android/PWA page and main.py agree on every query, for each real data set."""
    counts = {}

    def run_country(self, cc):
        mf = real_finder(cc)
        queries = []
        for q in gen_apk.EXAMPLES[cc] + COMMON + EXTRA[cc] + sample_queries(mf):
            if q not in queries:
                queries.append(q)
        n = self.check(mf, PAGE, os.path.join(WWW, "data"), cc, queries)
        self.assertGreater(n, 50)
        JsMatchesPython.counts[cc] = n

    def test_pk(self):
        self.run_country("PK")

    def test_in(self):
        self.run_country("IN")

    def test_bd(self):
        self.run_country("BD")

    def test_us(self):
        self.run_country("US")

    def test_ca(self):
        self.run_country("CA")

    def test_real_query_resolves(self):
        """Guard against a query list that silently tests nothing: the named PK/US examples must be found."""
        for cc, q in (("PK", "Glucophage XR"), ("PK", "Otoflox"), ("US", "Visine"), ("US", "Tylenol 8HR")):
            self.assertIsNotNone(real_finder(cc).match(q), (cc, q))


@unittest.skipIf(SKIP, SKIP or "")
class JsMatchesPythonOnFixture(Checker, unittest.TestCase):
    def test_fixture_rows(self):
        rows = [
            row("Glucophage XR", "Metformin", 100, "10's", "500mg"),
            row("Xormet XR", "Metformin", 60, "10's", "500mg"),
            row("Xormet", "Metformin", 20, "10's", "500mg"),
            row("Epilim EC 200mg", "Valproate", 90, "10's", "200mg"),
            row("Epilim Plain", "Valproate", 40, "10's", "200mg"),
            row("Cipro Eye Drops", "Ciprofloxacin", 100, "5ml", form="Drops"),
            row("Cipro Ear Drops", "Ciprofloxacin", 50, "5ml", form="Drops"),
            row("Cipro Tablet", "Ciprofloxacin", 80, "10's", "500mg"),
            row("Betaloc ZOK", "Metoprolol Succinate", 100, "10's", "50mg"),
            row("Lopressor", "Metoprolol Tartrate", 40, "10's", "50mg"),
            row("Mepro", "Metoprolol", 30, "10's", "50mg"),
            row("Orig", "Paracetamol", 100, "10's", "500mg"),
            row("Wide", "Paracetamol", 1200, "20x10's", "500mg"),
            row("Odd", "Paracetamol", 90, "20's Lemon", "500mg", status="out_of_stock"),
            row("Listed", "Paracetamol", 98, "10's", "500mg", status="listed"),
        ]
        rows += [row(f"Alt{k}", "Paracetamol", p, "10's", "500mg") for k, p in enumerate([95, 98, 102, 105])]
        rows.append(row("Low", "Paracetamol", 5, "10's", "500mg"))
        queries = ["Glucophage XR", "Xormet", "Glucophage", "Epilim EC 200mg", "Epilim", "Cipro Eye Drops",
                   "Cipro Ear Drops", "Cipro", "Betaloc ZOK", "Lopressor", "Mepro", "metoprolol succinate",
                   "metoprolol", "Orig", "Orig 500mg", "Wide", "Low", "Alt1", "Listed", "paracetamol", "metformin",
                   "zzqqxx", "orgi"]
        with fixture_finder(rows) as mf, tempfile.TemporaryDirectory() as tmp:
            data, _ = gen_apk.export_country("PK")
            os.makedirs(os.path.join(tmp, "data"))
            with open(os.path.join(tmp, "data", "PK.json"), "w", encoding="utf-8") as f:
                f.write(gen_apk.js(data))
            page = os.path.join(tmp, "index.html")
            with open(page, "w", encoding="utf-8") as f:
                f.write(gen_apk.page_html(["PK"]))
            n = self.check(mf, page, os.path.join(tmp, "data"), "PK", queries)
        self.assertEqual(n, len(queries))


def run_node(payload):
    """tests/js_engine_harness.js with {"texts": [...]} or {"render": [...]} (no country is loaded)."""
    payload = dict(payload, page=PAGE, dataDir=os.path.join(WWW, "data"), cc="PK")
    proc = subprocess.run([NODE, HARNESS], input=json.dumps(payload), capture_output=True, text=True,
                          encoding="utf-8", timeout=TIMEOUT)
    if proc.returncode != 0:
        raise AssertionError(f"node failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return json.loads(proc.stdout)


class Cards(html.parser.HTMLParser):
    """What a drug-information page shows, as [(kind, text)]: the same list from the web template and from the
    Android page, whatever their markup (class names differ). Only inside `roots` (class names) when given."""
    WEB = {"pt-head": "head", "section-label": "label", "text": "text", "section-src": "src",
           "source": "note"}
    APP = {"ph": "head", "lb": "label", "tx": "text", "sr": "src", "src": "note"}

    def __init__(self, kinds, roots=None):
        super().__init__(convert_charrefs=True)
        self.kinds, self.roots, self.stack, self.events, self.inside = kinds, roots, [], [], 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if self.roots and self.roots & set(classes):
            self.inside += 1
        kind = {"li": "point", "h3": "title"}.get(tag) or next((self.kinds[c] for c in classes if c in self.kinds), None)
        self.stack.append([tag, kind, [], bool(self.roots and self.roots & set(classes)), a.get("href")])
        if "data-age-info" in a:
            self.events.append(("age", a["data-age-info"] + (" hidden" if "hidden" in a else "")))

    def handle_data(self, data):
        for frame in self.stack:
            frame[2].append(data)

    def handle_endtag(self, tag):
        while self.stack:
            t, kind, buf, root, href = self.stack.pop()
            text = " ".join("".join(buf).split())
            if kind and (not self.roots or self.inside):
                self.events.append((kind, text))
            if t == "a" and href and (not self.roots or self.inside):
                self.events.append(("link", href + " " + text))
            if root:
                self.inside -= 1
            if t == tag:
                break


def cards(text, kinds, roots=None):
    parser = Cards(kinds, roots)
    parser.feed(text)
    parser.close()
    return parser.events


@unittest.skipIf(SKIP, SKIP or "")
class JsInfoRendering(unittest.TestCase):
    """Drug information as points: the Android page (JavaScript) and main.as_points / the web template agree."""

    def test_as_points_parity(self):
        texts = points_corpus()
        self.assertGreaterEqual(len(texts), 700)
        got = run_node({"texts": texts})["points"]
        self.assertEqual(len(got), len(texts))
        bad = [(t, g, as_points(t)) for t, g in zip(texts, got) if [list(x) for x in as_points(t)] != g]
        self.assertEqual(bad[:3], [], f"{len(bad)} of {len(texts)} differ")

    INFO = {"gkey": "paracetamol", "status": "ok", "about": "acetaminophen", "about_text": "About <b>text</b>",
            "uses": "Pain relief:\n- Headache\n- Fever\nAlso used for colds.\n" + "Take care with this medicine. " * 9,
            "side_effects": "Common:\n- Nausea <script>alert(\"x\")</script> & 'q'\nDo NOT use with nitrates (heart "
                            "medications)\nRare:\n- Rash\n* Itch",
            "warnings": "Warning text", "precautions": "Precaution text", "pregnancy": "Pregnancy: label text",
            "child_use": "Child text", "older_use": "Older text", "fetched": "2026-12-18",
            "sources": {"about_text": "medlineplus", "uses": "curated", "side_effects": "fda", "warnings": "fda",
                        "precautions": "fda", "pregnancy": "fda", "child_use": "fda", "older_use": "fda"},
            "fda": {"name": "ACETAMINOPHEN", "route": "oral", "date": "2026-01-02"},
            "links": {"fda": "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=x",
                      "medlineplus": "https://medlineplus.gov/druginfo/meds/a1.html"}}

    def web(self, info):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("B", "Paracetamol", 80, "10's", "500mg")]
        with fixture_finder(rows) as mf, webapp.app.test_request_context():
            res = mf.search("Orig", fetch_info=False)
            res["drug_info"] = info
            body = render_template("index.html", result=res, shown=webapp.build_view(res, "cheapest"), query="Orig",
                                   error="", suggestions=[], stats=webapp.stats_for(mf), country="PK",
                                   countries=[("PK", "Pakistan")], currency="Rs")
        return res["generic"], body

    def app(self, generic, info, pending=False):
        out = run_node({"render": [{"res": {"generic": generic, "orig": None}, "info": info, "pending": pending}]})
        key, more = out["html"][0]
        return key, more

    def test_cards_match_web(self):
        for name, info in (("full", self.INFO),
                           ("no side effects", dict(self.INFO, side_effects=None)),
                           ("no uses, no pregnancy", dict(self.INFO, uses=None, pregnancy=None)),
                           ("plain text only", dict(self.INFO, uses="One line", side_effects="Two lines\nsecond"))):
            with self.subTest(name):
                generic, body = self.web(info)
                key, more = self.app(generic, info)
                web = cards(body, Cards.WEB, {"drug-key", "drug-info"})
                android = cards(key + more, Cards.APP)
                self.assertEqual(web, android)
                self.assertTrue(any(k == "note" and t.endswith(SAFETY_NOTE) for k, t in android))
                self.assertIn(("age", "child hidden"), android)
                self.assertIn(("age", "older hidden"), android)
                self.assertNotIn("<script>alert", key + more)
                self.assertNotIn("<b>text", key + more)
                # Uses and Side effects are key cards, not sections of the "More about" card
                self.assertNotIn(("label", "Uses"), android)
                self.assertNotIn(("label", "Side effects"), android)
                if name == "full":
                    self.assertIn(("head", "Pain relief"), android)
                    self.assertIn(("point", "Headache"), android)
                    self.assertIn(("point", "Do NOT use with nitrates (heart medications)"), android)
                    self.assertIn(("point", "Nausea <script>alert(\"x\")</script> & 'q'"), android)
                    self.assertTrue(any(k == "title" and t.startswith("More about") for k, t in android))
                    self.assertEqual(sorted(t for k, t in android if k == "link"),
                                     sorted(url + " " + label for label, url in info_view(info, generic)["links"]))
                    self.assertTrue(any(k == "src" and "label for ACETAMINOPHEN (oral)" in t for k, t in android))

    def test_pending_lookup_shows_loading_text_only(self):
        generic, _ = self.web(self.INFO)
        _, more = self.app(generic, self.INFO, pending=True)
        notes = [t for k, t in cards(more, Cards.APP) if k == "note"]
        self.assertEqual(len(notes), 2)   # the loading text, then the links and the safety note
        self.assertTrue(notes[0].startswith(INFO_TEXT["loading"]), notes)
        self.assertTrue(notes[1].endswith(SAFETY_NOTE), notes)


class FindNode(unittest.TestCase):
    def test_none_without_node(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("shutil.which", return_value=None), \
                mock.patch("os.path.isfile", return_value=False):
            os.environ.pop("NODE", None)
            self.assertIsNone(find_node())

    def test_env_wins(self):
        with mock.patch.dict(os.environ, {"NODE": "X:/n/node.exe"}), mock.patch("os.path.isfile", return_value=True):
            self.assertEqual(find_node(), "X:/n/node.exe")

    def test_path_lookup(self):
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("shutil.which", return_value="/usr/bin/node"):
            os.environ.pop("NODE", None)
            self.assertEqual(find_node(), "/usr/bin/node")


if __name__ == "__main__":
    unittest.main()
