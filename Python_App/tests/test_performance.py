"""The speed-ups of Prompt 6 must not change any answer: the new matching code is compared with a verbatim copy of the
previous code, and the shared FinderPool is checked for the locking rules. No timing assertions, no network."""
import os
import random
import re
import tempfile
import threading
import unittest
from unittest import mock

import fixtures  # noqa: F401  (sets sys.path)
import main
from drug_knowledge import normalize_generic
from fixtures import fixture_finder, real_finder, row


# --------------------------------------------------------------------------- the previous implementation (verbatim)
def old_levenshtein(a, b):
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for x in range(1, len(a) + 1):
        cur = [x]
        for y in range(1, len(b) + 1):
            cur.append(min(prev[y] + 1, cur[y - 1] + 1, prev[y - 1] + (a[x - 1] != b[y - 1])))
        prev = cur
    return prev[len(b)]


def old_close_matches(q, names, cutoff, n):
    scored = []
    for s in names:
        if not s or s[0] != q[:1] or abs(len(s) - len(q)) > 4:
            continue
        score = 1 - old_levenshtein(q, s) / max(len(q), len(s))
        if score >= cutoff:
            scored.append((-score, s))
    scored.sort()
    return [s for _, s in scored[:n]]


_ROUTE_ANY = re.compile("|".join(f"(?:{v})" for v in main._ROUTE_PATTERNS.values()))


def old_route_of(brand, pack, generic, form):
    order = main._ROUTE_ORDER.get(form)
    if not order:
        return ""
    pack = "" if pack is None or str(pack).lower() == "nan" else str(pack)
    text = f"{brand} {pack} {generic}".lower()
    if not _ROUTE_ANY.search(text):
        return ""
    for route in order:
        if route == "eye/ear":
            hit = main._ROUTE_RE["eye"].search(text) and main._ROUTE_RE["ear"].search(text)
        elif route == "mouth_tab":
            hit, route = main._MOUTH_TAB.search(text), "mouth"
        else:
            hit = main._ROUTE_RE[route].search(text)
        if hit:
            return route
    return ""


def old_match(mf, query):
    """MedicineFinder.match as it was before Prompt 6 (plain scans, the old close_matches)."""
    q = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q:
        return None
    qg = normalize_generic(q)
    if qg in mf.generic_index:
        return "generic", qg
    if q in mf.brand_index:
        pref = mf.base_to_name.get(q)
        if (pref and pref != q and mf.brand_index[q]["form"] != main.TABLET
                and mf.brand_index[pref]["form"] == main.TABLET):
            return "brand", pref
        return "brand", q
    if q in mf.base_to_name:
        return "brand", mf.base_to_name[q]
    if len(q) >= 2:
        for kind, names in (("brand", mf.all_names), ("generic", mf.all_generics)):
            hits = [n for n in names if n.startswith(q)]
            if hits:
                return kind, min(hits, key=lambda n: (len(n), n))
    if len(q) >= 3:
        word = re.compile(r"\b" + re.escape(q))
        for kind, names in (("brand", mf.all_names), ("generic", mf.all_generics)):
            hits = [n for n in names if word.search(n)]
            if hits:
                return kind, min(hits, key=lambda n: (len(n), n))
        words = q.split()
        if len(words) > 1:
            pats = [re.compile(r"\b" + re.escape(w)) for w in words]
            hits = [n for n in mf.all_names if all(p.search(n) for p in pats)]
            if hits:
                return "brand", min(hits, key=lambda n: (len(n), n))
        close = old_close_matches(q, mf.all_bases, 0.8, 1)
        if close:
            return "brand", mf.base_to_name[close[0]]
        close = old_close_matches(qg, mf.all_generics, 0.8, 1)
        if close:
            return "generic", close[0]
    return None


def old_suggestions(mf, query, n=5):
    q = (query or "").strip().lower()
    if not q:
        return []
    return [mf.brand_index[mf.base_to_name[b]]["brand"] for b in old_close_matches(q, mf.all_bases, 0.6, n)]


def typos(name):
    """The name itself plus a letter dropped, two letters swapped and a letter changed in the middle."""
    out = [name]
    mid = len(name) // 2
    if len(name) > 3:
        out += [name[:mid] + name[mid + 1:], name[:mid] + name[mid + 1] + name[mid] + name[mid + 2:],
                name[:mid] + "z" + name[mid + 1:]]
    return out


def sample_queries(mf, count):
    names, gens = mf.all_names, mf.all_generics
    k = max(1, len(names) // count)
    qs = []
    for n in names[::k][:count]:
        w = n.split()
        qs += typos(n) + [w[0], " ".join(w[:2]), f"{w[0]} {w[-1]}"]
    kg = max(1, len(gens) // max(1, count // 3))
    for g in gens[::kg][:max(1, count // 3)]:
        qs += [g, g[:-1], g[:max(3, len(g) - 3)]]
    return qs


FIXTURE_ROWS = [
    row("Novidat Tablets 500Mg", "Ciprofloxacin", 120, "10's", "500mg"),
    row("Ciloxon Tablets 500Mg", "Ciprofloxacin", 100, "10's", "500mg"),
    row("Panadol Tablets 500Mg", "Paracetamol", 50, "20's", "500mg"),
    row("Panadol Extra Tablets", "Paracetamol/Caffeine", 60, "20's", "500mg/65mg"),
    row("Panadol Syrup 120Mg/5Ml", "Paracetamol", 70, "60ml", "120mg/5ml"),
    row("Augmentin 625Mg Tablets", "Amoxicillin/Clavulanic Acid", 400, "6's", "500mg/125mg"),
    row("Augmentin Suspension", "Amoxicillin/Clavulanic Acid", 300, "60ml", "125mg/31mg/5ml"),
    row("Dolo 650 Tablet", "Paracetamol", 30, "15's", "650mg"),
    row("Dologel Gel", "Diclofenac", 90, "30g", "1%"),
    row("Tab Tab Combo Tablets", "Metformin", 40, "30's", "500mg"),
    row("Glycomet SR 500 Tablet", "Metformin", 45, "20's", "500mg"),
    row("Ünïcødé Tablets 250Mg", "Levofloxacin", 80, "5's", "250mg"),
    row("Xanthium " + "x" * 90 + " Tablets", "Ranitidine", 20, "10's", "150mg"),
    row("Ab Cd Ef Gh Tablets", "Aspirin", 15, "10's", "75mg"),
    row("500 Plus Tablets", "Calcium", 35, "30's", "500mg"),
]
FIXTURE_QUERIES = ["novidat tablets 500mg", "novidat", "nov", "ciprofloxacin", "cipro", "500mg", "(500", "-", "tab tab",
                   "a b c d e f g h", "ünï", "\u00fcn\u00efc\u00f8de", "x" * 100, "novidat 500mg", "panadol 500",
                   "panadoll", "augmentn", "augmentin", "paracetamol", "paracetamoll", "dolo", "dol", "glycomet sr 500",
                   "tab 500", "zzqqxx", "ab cd", "cd ab", "  PANADOL  ", "p", "", " ", "é", "500", "mg 500", "gel",
                   "ranitidin", "levofloxacine", "diclofenac", "metformin 500", "e f", "cd gh ab", "\U0001F48A"]


class ReferenceEquivalence(unittest.TestCase):
    def test_levenshtein_limit(self):
        words = ["", "a", "ab", "panadol", "panadoll", "augmentin", "augmentn", "novidat", "ciloxon", "xyzzy"]
        for a in words:
            for b in words:
                full = old_levenshtein(a, b)
                self.assertEqual(main._levenshtein(a, b), full, (a, b))
                for limit in range(0, 6):
                    got = main._levenshtein(a, b, limit)
                    self.assertEqual(got if got <= limit else None, full if full <= limit else None, (a, b, limit))

    def test_levenshtein_limit_random_pairs(self):
        rng = random.Random(6)
        for _ in range(3000):
            a = "".join(rng.choice("abc d") for _ in range(rng.randint(0, 9)))
            b = "".join(rng.choice("abc d") for _ in range(rng.randint(0, 9)))
            full = old_levenshtein(a, b)
            for limit in range(0, 6):
                got = main._levenshtein(a, b, limit)
                self.assertEqual(got if got <= limit else None, full if full <= limit else None, (a, b, limit))

    def test_max_edits_matches_the_cutoff_rule(self):
        for cutoff in (0.6, 0.8):
            for m in range(1, 60):
                d = main._max_edits(m, cutoff)
                self.assertGreaterEqual(1 - d / m, cutoff)
                self.assertTrue(d == m or 1 - (d + 1) / m < cutoff, (m, cutoff))

    def test_close_matches_same_as_old_on_canada(self):
        mf = real_finder("CA")
        queries = sample_queries(mf, 75)[:300]
        self.assertGreaterEqual(len(queries), 250)
        for cutoff in (0.6, 0.8):
            for n in (1, 5):
                for q in queries:
                    self.assertEqual(main.close_matches(q, mf.all_bases, cutoff, n),
                                     old_close_matches(q, mf.all_bases, cutoff, n), (q, cutoff, n))

    def test_match_and_suggestions_same_as_old_on_fixture(self):
        with fixture_finder(FIXTURE_ROWS) as mf:
            for q in FIXTURE_QUERIES:
                self.assertEqual(mf.match(q), old_match(mf, q), repr(q))
                self.assertEqual(mf.suggestions(q), old_suggestions(mf, q), repr(q))
            self.assertEqual(mf.match("novidat 500mg"), ("brand", "novidat tablets 500mg"))
            self.assertEqual(mf.match("nov"), ("brand", "novidat tablets 500mg"))
            self.assertEqual(mf.match("cd ab"), ("brand", "ab cd ef gh tablets"))   # words in any order
            self.assertIsNone(mf.match("zzqqxx"))
            self.assertIsNone(mf.match("(500"))

    def test_match_same_as_old_on_real_data(self):
        for cc, count in (("PK", 50), ("CA", 50)):
            mf = real_finder(cc)
            queries = sample_queries(mf, count)[:150] + ["zzqqxx", "a b c d e f g h", "500mg", "(500", "-", "x" * 100,
                                                         "tab 500", "\u00dcn\u00efc\u00f8de", "\u00e9"]
            for q in queries:
                with self.subTest(cc=cc, q=q):
                    self.assertEqual(mf.match(q), old_match(mf, q))
                    self.assertEqual(mf.suggestions(q), old_suggestions(mf, q))

    def test_route_of_same_as_old(self):
        for cc in ("PK", "CA"):
            for r in real_finder(cc).records:
                args = (r["brand"], r["pack_size"], r["generic"], r["form"])
                self.assertEqual(main.route_of(*args), old_route_of(*args), args)
        forms = [main.TABLET, "Drops", "Cream/Gel", "Liquid", "Other", "Suppository", "Sachet", "Injection", "Topical"]
        texts = ["Eye Drops", "Ear Drops", "Eye/Ear Drops", "Nasal Spray", "Vaginal Cream", "Rectal", "Oral Gel mouth",
                 "Sublingual Tablets", "Buccal", "Dusting Powder", "Scalp Lotion", "plain tablets", "", "nan"]
        for form in forms:
            for t in texts:
                for pack in (None, "nan", "10's", t):
                    self.assertEqual(main.route_of(t, pack, "x", form), old_route_of(t, pack, "x", form),
                                     (form, t, pack))


class FakeFinder:
    """Stands in for MedicineFinder: construction is slow and counted; nothing is read from disk."""
    built = []
    gate = None        # when set, constructing IN signals `started` and waits for `release`
    started = threading.Event()
    release = threading.Event()

    def __init__(self, country, online=True, drug_info=None):
        type(self).built.append(country)
        if country == "IN" and type(self).gate:
            type(self).started.set()
            type(self).release.wait(5)
        self.country = country


class PoolConcurrency(unittest.TestCase):
    def setUp(self):
        FakeFinder.built, FakeFinder.gate = [], False
        FakeFinder.started, FakeFinder.release = threading.Event(), threading.Event()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch("main.MedicineFinder", FakeFinder),
                  mock.patch("main.DRUG_CACHE", os.path.join(tmp.name, "cache.json"))):
            p.start()
            self.addCleanup(p.stop)

    def test_loaded_country_is_not_blocked_by_another_loading(self):
        pool = main.FinderPool(online=False)
        pk = pool.get("PK")
        FakeFinder.gate = True
        loader = threading.Thread(target=pool.get, args=("IN",))
        loader.start()
        self.assertTrue(FakeFinder.started.wait(5), "IN never started loading")
        again = pool.get("PK")                         # IN is still under construction here
        still_loading = not FakeFinder.release.is_set() and loader.is_alive()
        FakeFinder.release.set()
        loader.join(10)
        self.assertTrue(still_loading, "get('PK') waited for IN to finish loading")
        self.assertIs(again, pk)

    def test_country_is_built_once_for_many_threads(self):
        pool = main.FinderPool(online=False)
        barrier = threading.Barrier(8)
        got = []

        def work():
            barrier.wait()
            got.append(pool.get("IN"))

        threads = [threading.Thread(target=work) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(FakeFinder.built.count("IN"), 1)
        self.assertEqual(len(got), 8)
        self.assertTrue(all(g is got[0] for g in got))

    def test_unknown_country_falls_back_to_default(self):
        pool = main.FinderPool(online=False)
        self.assertEqual(pool.get("zz").country, main.DEFAULT_COUNTRY)
        self.assertIs(pool.get(None), pool.get(main.DEFAULT_COUNTRY.lower()))


class ConcurrentSearches(unittest.TestCase):
    def test_threads_get_the_serial_answers(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("A", "Paracetamol", 80, "10's", "500mg"),
                row("B", "Paracetamol", 70, "10's", "250mg"), row("Novidat Tablets 500Mg", "Ciprofloxacin", 120)]
        queries = ["Orig", "orig", "paracetamol", "novidat 500mg", "zzqqxx", "oriq", "a", "B", "nov"]
        with fixture_finder(rows) as mf:
            serial = {q: mf.search(q, fetch_info=False) for q in queries}
            sugg = {q: mf.suggestions(q) for q in queries}
            errors, results = [], []

            def work(seed):
                try:
                    for i in range(25):
                        q = queries[(seed + i) % len(queries)]
                        results.append((q, mf.search(q, fetch_info=False), mf.suggestions(q)))
                except Exception as e:   # noqa: BLE001
                    errors.append(e)

            threads = [threading.Thread(target=work, args=(s,)) for s in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 8 * 25)
        for q, res, tips in results:
            self.assertEqual(res, serial[q], q)
            self.assertEqual(tips, sugg[q], q)


if __name__ == "__main__":
    unittest.main()
