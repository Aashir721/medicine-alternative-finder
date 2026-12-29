"""The Android page (gen_apk.py) must mirror the Python filters without re-implementing the classifiers."""
import json
import os
import re
import unittest

import fixtures  # noqa: F401  (sets sys.path)
import gen_apk
from drug_knowledge import SYNONYMS, _KEEP_SALTS
from fixtures import fixture_finder, row
from main import (FDA_CFG, FDA_EXCERPT_END, FDA_EXCERPTS, FDA_HEAD, FDA_HEAD_NEXT, FDA_XREF, FORM_ROUTE_WORDS, INFO_AGE_SECTIONS,
                  INFO_CFG, INFO_KEY_SECTIONS, INFO_SECTIONS, INFO_SOURCES, INFO_TEXT, NO_SAVING_REASONS, NO_STATUS_NOTE,
                  POPULAR_LABELS, RELEASE_LABELS, ROUTE_LABELS, SAFETY_NOTE, STATUS_LABELS, UNIT_LABELS,
                  available_countries)


def embedded(html, name):
    """The JSON value written after `name=` in the page script."""
    return json.JSONDecoder().raw_decode(html[html.index(name + "=") + len(name) + 1:])[0]


def spread(mapping, n):
    """Same as spread() in the page: sparse {class: [row numbers]} -> one value per row."""
    out = [""] * n
    for cls, idx in (mapping or {}).items():
        for i in idx:
            out[i] = cls
    return out


class PageHtml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = gen_apk.page_html(["PK"])

    def test_keep_salts_and_labels_embedded(self):
        norm = embedded(self.html, "NORM")
        self.assertEqual(norm["keep"], {k: list(v) for k, v in _KEEP_SALTS.items()})
        labels = embedded(self.html, "LABELS")
        self.assertEqual(labels, {"release": RELEASE_LABELS, "route": ROUTE_LABELS, "status": STATUS_LABELS,
                                  "units": UNIT_LABELS, "reasons": NO_SAVING_REASONS, "nostatus": NO_STATUS_NOTE,
                                  "popular": {k: list(v) for k, v in POPULAR_LABELS.items()}})
        self.assertNotIn("__LABELS__", self.html)

    def test_js_uses_precomputed_values(self):
        for text in ("b.rel===orig.rel", "b.route===orig.route", "b.ckey===orig.ckey", "NORM.keep",
                     "spread(d.rel,n)", "spread(d.rt,n)", "spread(d.ck,n)"):
            self.assertIn(text, self.html)

    def test_classification_literals_not_in_page(self):
        # Prompt 4: the label-route words of FORM_ROUTE_WORDS ("ophthalmic" ...) are shared data, not a classifier
        low = self.html.replace(gen_apk.js(FORM_ROUTE_WORDS), "").lower()
        for text in ("sustained", "zok", "ophth", "gastro", "spansule", "retard",
                     "oromucosal", "haemorrhoid", "strip of", "dawaai.pk"):   # pack-size parsing stays in Python
            self.assertNotIn(text, low)

    def test_synonym_patterns_are_javascript_safe(self):
        for pattern, _ in SYNONYMS:
            for bad in ("(?P", "(?i", r"\A", r"\Z"):
                self.assertNotIn(bad, pattern)


    def test_info_constants_embedded(self):
        # the Android page must show exactly what the Python constants say (JSON round trip: tuples -> lists)
        same = lambda value: json.loads(json.dumps(value))
        for name, value in (("INFO_SECTIONS", INFO_SECTIONS), ("INFO_AGE_SECTIONS", INFO_AGE_SECTIONS),
                            ("INFO_SOURCES", INFO_SOURCES), ("INFO_TEXT", INFO_TEXT), ("INFO_CFG", INFO_CFG),
                            ("FDA_CFG", FDA_CFG), ("FORM_ROUTE_WORDS", FORM_ROUTE_WORDS),
                            ("SAFETY_NOTE", SAFETY_NOTE)):
            self.assertEqual(embedded(self.html, name), same(value), name)
        for text in ('altmed_info3:', 'altmed_info2:', SAFETY_NOTE, INFO_TEXT["pregnancy_reminder"]):
            self.assertIn(text, self.html)
        self.assertNotIn("Always consult" + " your doctor", self.html)

    def test_key_sections_embedded(self):
        # one list (main.INFO_KEY_SECTIONS) decides what is shown first, as points, on the web and Android pages
        self.assertEqual(embedded(self.html, "KEY_SECTIONS"), list(INFO_KEY_SECTIONS))
        self.assertEqual(self.html.count("KEY_SECTIONS="), 1)
        self.assertEqual(self.html.count('"Uses","Side effects"'), 1)   # only the embedded list, no second copy in the JavaScript
        with open(os.path.join(gen_apk.BASE, "templates", "index.html"), encoding="utf-8") as f:
            template = f.read()
        self.assertIn("INFO_KEY_SECTIONS", template)
        self.assertNotRegex(template, r"[\[(]\s*[\"']Uses[\"']\s*,")   # ... nor in the web template

    def test_fda_patterns_js_safe(self):
        patterns = [FDA_HEAD, FDA_HEAD_NEXT, FDA_XREF, FDA_EXCERPT_END, *FDA_EXCERPTS.values()]
        for pattern in patterns:
            re.compile(pattern)
            for bad in ("(?P", "(?i", "(?<", r"\A", r"\Z", "(?s", "(?x"):
                self.assertNotIn(bad, pattern)
        self.assertEqual(json.loads(json.dumps(FDA_CFG))["head"], FDA_HEAD)
        self.assertEqual(json.loads(json.dumps(FDA_CFG))["head_next"], FDA_HEAD_NEXT)
        self.assertIn("FDA_CFG.head_next", self.html)

    def test_js_never_reads_dosage_fields(self):
        self.assertNotIn("dosage_and_administration", self.html)
        self.assertNotIn("information_for_patients", self.html)

    def test_written_pages_are_current(self):
        pages = [os.path.join(d, "index.html") for d in gen_apk.OUTPUT_DIRS]
        if not all(os.path.exists(p) for p in pages):
            self.skipTest("gen_apk.py has not been run")
        texts = []
        for p in pages:
            with open(p, encoding="utf-8") as f:
                texts.append(f.read())
        self.assertEqual(texts[0], texts[1])
        self.assertEqual(texts[0], gen_apk.page_html(available_countries()), "run gen_apk.py")


class ExportRoundTrip(unittest.TestCase):
    def test_export_reproduces_python_classes(self):
        rows = [
            row("Glucophage XR", "Metformin", 100, "10's", "500mg"),
            row("Xormet", "Metformin", 20, "10's", "500mg"),
            row("Epilim EC 200mg", "Valproate", 90, "10's", "200mg"),
            row("Cipro Eye Drops", "Ciprofloxacin", 100, "5ml", form="Drops"),
            row("Cipro Ear Drops", "Ciprofloxacin", 50, "5ml", form="Drops"),
            row("Betaloc ZOK", "Metoprolol Succinate", 100, "10's", "50mg"),
            row("Lopressor", "Metoprolol Tartrate", 40, "10's", "50mg"),
            row("Mepro", "Metoprolol", 30, "10's", "50mg"),
        ]
        with fixture_finder(rows) as mf:
            data, mf2 = gen_apk.export_country("PK")
        n = len(data["b"])
        self.assertEqual(n, len(rows))
        rel, rt, ck = spread(data["rel"], n), spread(data["rt"], n), spread(data["ck"], n)
        self.assertTrue(any(rel) and any(rt) and any(ck))
        for i, rec in enumerate(mf2.records):
            self.assertEqual(rel[i], rec["release"], rec["brand"])
            self.assertEqual(rt[i], rec["route"], rec["brand"])
            self.assertEqual(ck[i] or data["G"][data["g"][i]], rec["ckey"], rec["brand"])
        json.dumps(data)   # serialisable

    def test_units_and_price_flags_round_trip(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("Wide", "Paracetamol", 1200, "20x10's", "500mg"),
                row("Odd", "Paracetamol", 90, "20's Lemon", "500mg")]
        rows += [row(f"Alt{k}", "Paracetamol", p, "10's", "500mg") for k, p in enumerate([95, 98, 102, 105])]
        rows.append(row("Low", "Paracetamol", 5, "10's", "500mg"))
        with fixture_finder(rows):
            data, mf = gen_apk.export_country("PK")
        self.assertEqual(len(data["u"]), len(mf.records))
        for rec, u in zip(mf.records, data["u"]):
            self.assertEqual(u or None, rec["units"], rec["brand"])
        self.assertEqual(sorted(data["pf"]), [i for i, r in enumerate(mf.records) if r["price_flag"]])
        self.assertEqual([mf.records[i]["brand"] for i in data["pf"]], ["Low"])
        self.assertIn(0, data["u"])   # unknown units are exported as 0

    def test_export_info_keys(self):
        rows = [row("Panadol", "Paracetamol", 100, "10's", "500mg"), row("Brufen", "Ibuprofen", 50, "10's", "400mg"),
                row("Unknown", "Zzzunknown", 50, "10's", "400mg")]
        with fixture_finder(rows):
            data, _ = gen_apk.export_country("PK")
        self.assertEqual(sorted(data["info"]), ["ibuprofen", "paracetamol"])
        for gkey, entry in data["info"].items():
            self.assertEqual(sorted(entry), ["side_effects", "uses"], gkey)   # label sections come online, never from the file

    def test_no_units_column_without_units(self):
        rows = [row("Cipro Eye Drops", "Ciprofloxacin", 100, "5ml", form="Drops")]
        with fixture_finder(rows):
            data, _ = gen_apk.export_country("PK")
        self.assertNotIn("u", data)
        self.assertEqual(data["pf"], [])


if __name__ == "__main__":
    unittest.main()
