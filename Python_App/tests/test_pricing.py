"""Unit prices, exact / comparable tiers, price checks, availability and honest labels (Prompt 3). No network."""
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

import main
from fixtures import fixture_finder, real_finder, row
from main import (NO_SAVING_REASONS, POPULAR_LABELS, STATUS_LABELS, TABLET, UNIT_LABELS, pack_units, popular_label)


def names(rows):
    return [b["brand"] for b in rows]


class PackUnits(unittest.TestCase):
    """pack_units(pack, form, source, country): what one price buys, per source."""

    TABLE = [
        # (pack, form, source, country, expected)
        ("20x10's", TABLET, "drap.gov.pk", "PK", 200),
        ("1's", TABLET, "drap.gov.pk", "PK", 1),
        ("10\u2019s", TABLET, "drap.gov.pk", "PK", 10),
        ("200\ufffds", TABLET, "drap.gov.pk", "PK", 200),
        ("1 x10", TABLET, "drap.gov.pk", "PK", 10),
        ("10's x 10 Blister", TABLET, "drap.gov.pk", "PK", 100),
        ("1 TABLET", TABLET, "drap.gov.pk", "PK", 1),
        ("20's Lemon Flavoured", TABLET, "drap.gov.pk", "PK", None),
        ("0's", TABLET, "drap.gov.pk", "PK", None),
        ("20 x 10's", TABLET, "dawaai.pk", "PK", 10),
        ("1x10's", TABLET, "dawaai.pk", "PK", 10),
        ("10", TABLET, "dawaai.pk", "PK", None),
        ("14s", TABLET, "dawaai.pk", "PK", None),
        ("1 strip = 10 tablets", TABLET, "dvago.pk", "PK", 10),
        ("1 bottle = 30 tablets", TABLET, "dvago.pk", "PK", 30),
        ("1 box = 1 strip; 1 strip = 10 tablets", TABLET, "dvago.pk", "PK", 10),
        ("1 box = 3 strips; 1 strip = 10 tablets", TABLET, "dvago.pk", "PK", None),
        ("strip of 15 tablets", TABLET, "1mg", "IN", 15),
        ("strip of 10 tablet sr", TABLET, "1mg", "IN", 10),
        ("strip of 10 soft gelatin capsules", TABLET, "1mg", "IN", 10),
        ("strip of 10 chewable tablets", TABLET, "1mg", "IN", 10),
        ("strip of 5 ml tablet", TABLET, "1mg", "IN", None),
        ("strip of 4 tablet combikit", TABLET, "1mg", "IN", None),
        ("box of 1 Tablet Combikit", TABLET, "1mg", "IN", None),
        ("510's pack", TABLET, "medex", "BD", 1),
        ("(5 & 5) tablet kit", TABLET, "medex", "BD", None),
        ("120ml", "Liquid", "drap.gov.pk", "PK", 120),
        ("bottle of 60 ml syrup", "Liquid", "1mg", "IN", 60),
        ("100 ml bottle", "Liquid", "medex", "BD", 100),
        ("5ml x 10's", "Liquid", "drap.gov.pk", "PK", None),
        ("30g", "Cream/Gel", "drap.gov.pk", "PK", None),
        ("10's", TABLET, "fda", "US", None),
        ("10's", TABLET, "", "CA", None),
    ]

    def test_table(self):
        for pack, form, source, cc, want in self.TABLE:
            self.assertEqual(pack_units(pack, form, source, cc), want, (pack, source, cc))

    def test_missing_pack(self):
        self.assertIsNone(pack_units("", TABLET, "drap.gov.pk", "PK"))
        self.assertIsNone(pack_units(None, TABLET, "drap.gov.pk", "PK"))


def pf_rows(count=6, low=True):
    """`count` rows of ~10 per tablet plus (optionally) one 0.5 per tablet; one strength, one generic."""
    rows = [row("Orig", "Paracetamol", 100, "10's", "500mg")]
    for k, price in enumerate([90, 95, 98, 102, 105][:count - 1]):
        rows.append(row(f"Alt{k}", "Paracetamol", price, "10's", "500mg"))
    if low:
        rows.append(row("Low", "Paracetamol", 5, "10's", "500mg"))
    return rows


class PriceFlags(unittest.TestCase):
    def test_low_row_flagged_listed_never_cheapest(self):
        with fixture_finder(pf_rows()) as mf:
            res = mf.search("Orig", fetch_info=False)
            low = next(b for b in res["brands"] if b["brand"] == "Low")
            self.assertTrue(low["price_flag"])
            self.assertIn(low, res["exact"])
            self.assertNotEqual(res["cheapest"]["brand"], "Low")
            self.assertEqual(res["cheapest"]["brand"], "Alt0")      # 9.0 per tablet
            self.assertAlmostEqual(res["saving_per_unit"], 1.0)
            self.assertAlmostEqual(res["saving"], 10.0)
            self.assertEqual(sum(b["price_flag"] for b in mf.records), 1)

    def test_small_group_not_checked(self):
        with fixture_finder(pf_rows(count=3)) as mf:   # Orig, Alt0, Alt1 + Low = 4 rows
            self.assertFalse(any(b["price_flag"] for b in mf.records))

    def test_flagged_original_gives_no_saving(self):
        rows = [row("Orig", "Paracetamol", 5, "10's", "500mg")]
        rows += [row(f"Alt{k}", "Paracetamol", p, "10's", "500mg") for k, p in enumerate([90, 95, 98, 102, 105])]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertTrue(res["original"]["price_flag"])
            self.assertIsNone(res["saving"])
            self.assertEqual(res["no_saving_reason"], "original_price_suspect")

    def test_flags_are_not_search_state(self):
        with fixture_finder(pf_rows()) as mf:
            mf.search("Orig", fetch_info=False)
            for rec in mf.records:
                self.assertFalse({"tier", "exact"} & set(rec))


class Tiers(unittest.TestCase):
    def rows(self):
        return [
            row("Foo 500mg", "Paracetamol", 100, "10's", "500mg"),
            row("Bar A", "Paracetamol", 80, "10's", "500mg"),
            row("Bar B", "Paracetamol", 60, "10's", "250mg"),
            row("Bar C", "Paracetamol", 50, "10's", ""),                        # strength not listed
            row("Bar XR", "Paracetamol", 10, "10's", "500mg"),                  # other release: in neither tier
            row("Bar Eye Drops", "Paracetamol", 5, "5ml", "500mg", form="Drops"),   # other form
        ]

    def test_plain_name_has_both_tiers(self):
        with fixture_finder(self.rows()) as mf:
            res = mf.search("Foo", fetch_info=False)           # a plain name: no strength was asked for
            self.assertEqual(res["original"]["brand"], "Foo 500mg")
            self.assertEqual(names(res["exact"]), ["Bar A", "Foo 500mg"])
            self.assertEqual(sorted(names(res["comparable"])), ["Bar B", "Bar C"])
            self.assertEqual(res["comparable_hidden"], 0)
            self.assertEqual(names(res["brands"]), names(res["exact"]) + names(res["comparable"]))
            for tier in (res["exact"], res["comparable"]):
                self.assertNotIn("Bar XR", names(tier))
                self.assertNotIn("Bar Eye Drops", names(tier))

    def test_typed_strength_hides_comparable(self):
        with fixture_finder(self.rows()) as mf:
            res = mf.search("Foo 500mg", fetch_info=False)
            self.assertEqual(res["comparable"], [])
            self.assertEqual(res["comparable_hidden"], 2)
            self.assertEqual(res["strength"], "500mg")
            self.assertFalse(res["strength_fallback"])

    def test_only_original_exact_shows_comparable(self):
        rows = [row("Solo", "Paracetamol", 100, "10's", "500mg"), row("Other", "Paracetamol", 50, "10's", "250mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Solo", fetch_info=False)
            self.assertEqual(names(res["exact"]), ["Solo"])
            self.assertEqual(names(res["comparable"]), ["Other"])
            self.assertTrue(res["strength_fallback"])
            self.assertEqual(res["no_saving_reason"], "no_exact_alternative")
            self.assertIsNone(res["saving"])

    def test_no_strength_means_no_saving(self):
        rows = [row("Plain", "Paracetamol", 100, "10's", ""), row("Other", "Paracetamol", 50, "10's", "250mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Plain", fetch_info=False)
            self.assertEqual(names(res["exact"]), ["Plain"])
            self.assertEqual(res["no_saving_reason"], "original_no_strength")
            self.assertIsNone(res["cheapest"])

    def test_unreadable_pack_of_original(self):
        rows = [row("Orig", "Paracetamol", 100, "10", "500mg", source="dawaai.pk"),   # single number: unclear
                row("Alt", "Paracetamol", 50, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertIsNone(res["original"]["units"])
            self.assertEqual(res["no_saving_reason"], "original_no_pack_size")
            self.assertIsNone(res["saving"])

    def test_saving_is_per_unit_not_per_pack(self):
        rows = [row("Pk One", "Paracetamol", 100, "1 x 10", "500mg"), row("Pk Two", "Paracetamol", 150, "30's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Pk One", fetch_info=False)
            self.assertEqual(res["cheapest"]["brand"], "Pk Two")   # 5 per tablet against 10
            self.assertAlmostEqual(res["saving_per_unit"], 5)
            self.assertAlmostEqual(res["saving"], 50)              # for the 10 tablets of the original pack
            self.assertAlmostEqual(res["saving_pct"], 50)
            self.assertEqual(res["saving_unit"], "tablet/capsule")
            self.assertEqual(res["saving_units"], 10)

    def test_unreadable_pack_ranked_after_and_never_cheapest(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("Alt", "Paracetamol", 90, "10's", "500mg"),
                row("Weird", "Paracetamol", 1, "20's Lemon Flavoured", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertEqual(names(res["exact"]), ["Alt", "Orig", "Weird"])
            self.assertEqual(res["cheapest"]["brand"], "Alt")

    def test_already_cheapest(self):
        rows = [row("Orig", "Paracetamol", 50, "10's", "500mg"), row("Alt", "Paracetamol", 90, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertIsNone(res["saving"])
            self.assertEqual(res["no_saving_reason"], "already_cheapest")

    def test_generic_search_has_no_tiers(self):
        with fixture_finder(self.rows()) as mf:
            res = mf.search("paracetamol", fetch_info=False)
            self.assertIsNone(res["exact"])
            self.assertIsNone(res["comparable"])
            self.assertIsNone(res["no_saving_reason"])
            self.assertIsNone(res["release_notice"])
            self.assertIsNone(res["saving"])

    def test_every_reason_is_a_label_key(self):
        with fixture_finder(self.rows()) as mf:
            for q in ("Foo", "Foo 500mg", "Bar C", "Bar B", "Bar A"):
                res = mf.search(q, fetch_info=False)
                self.assertIn(res["no_saving_reason"] or "already_cheapest", NO_SAVING_REASONS)


class Availability(unittest.TestCase):
    def test_all_alternatives_out_of_stock(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"),
                row("A", "Paracetamol", 80, "10's", "500mg", status="out_of_stock"),
                row("B", "Paracetamol", 70, "10's", "500mg", status="out_of_stock")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertFalse(res["only_in_stores"])
            self.assertEqual(res["oos_hidden"], 0)
            self.assertTrue(res["all_out_of_stock"])
            self.assertEqual(sorted(names(res["brands"])), ["A", "B", "Orig"])

    def test_partial_out_of_stock(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"),
                row("A", "Paracetamol", 80, "10's", "500mg", status="out_of_stock"),
                row("B", "Paracetamol", 70, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertTrue(res["only_in_stores"])
            self.assertEqual(res["oos_hidden"], 1)
            self.assertFalse(res["all_out_of_stock"])
            self.assertEqual(names(res["brands"]), ["B", "Orig"])

    def test_out_of_stock_original_always_shown_in_exact(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg", status="out_of_stock"),
                row("A", "Paracetamol", 80, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
            self.assertIn("Orig", names(res["exact"]))

    def test_all_listed(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg", status="listed"),
                row("A", "Paracetamol", 80, "10's", "500mg", status="listed")]
        with fixture_finder(rows) as mf:
            self.assertTrue(mf.search("Orig", fetch_info=False)["all_listed"])
        rows[1]["status"] = "in_stock"
        with fixture_finder(rows) as mf:
            self.assertFalse(mf.search("Orig", fetch_info=False)["all_listed"])


class BareBrand(unittest.TestCase):
    def test_bare_brand_prefers_standard_tablet(self):
        rows = [row("Foo 1 SR", "Paracetamol", 50, "10's", "500mg"), row("Foo 500 Tablet", "Paracetamol", 40, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            self.assertEqual(mf.match("foo"), ("brand", "foo 500 tablet"))
            self.assertEqual(mf.match("foo 1 sr"), ("brand", "foo 1 sr"))

    def test_release_notice_for_bare_brand_only(self):
        rows = [row("Bar 8HR", "Paracetamol", 50, "10's Extended Release", "650mg"),
                row("Bar Extra Strength", "Paracetamol", 40, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("bar", fetch_info=False)
            self.assertEqual(res["original"]["brand"], "Bar 8HR")
            self.assertEqual(res["original"]["release"], "ER")
            self.assertEqual(res["release_notice"], {"matched": "Bar 8HR", "standard": ["Bar Extra Strength"]})
            self.assertIsNone(mf.search("Bar 8HR", fetch_info=False)["release_notice"])


class Labels(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(popular_label("PK")[0], "Well-known makers")
        self.assertTrue(popular_label("US")[0].startswith("Major manufacturers"))
        self.assertEqual(popular_label("BD"), POPULAR_LABELS["*"])
        self.assertEqual(set(STATUS_LABELS), {"in_stock", "out_of_stock", "listed"})
        self.assertEqual(STATUS_LABELS["listed"], "Availability unknown")
        self.assertEqual(UNIT_LABELS[TABLET], "tablet/capsule")


class RealPK(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mf = real_finder("PK")

    def s(self, q):
        return self.mf.search(q, fetch_info=False)

    def test_ac2_novidat(self):
        res = self.s("Novidat 500mg")
        o = res["original"]
        self.assertEqual(o["brand"], "Novidat Tablets 500Mg")
        self.assertEqual(o["units"], 10)
        self.assertAlmostEqual(o["unit_price"], 42.28, places=2)
        self.assertEqual(len(res["exact"]), 192)
        self.assertTrue(all(b["skey"] == "500mg" and b["release"] == "" and b["route"] == "" for b in res["exact"]))
        self.assertEqual(res["comparable"], [])
        self.assertEqual(res["comparable_hidden"], 304)
        self.assertEqual(res["strength"], "500mg")
        self.assertEqual(res["cheapest"]["brand"], "Ciloxon 500mg tablets")
        self.assertAlmostEqual(res["cheapest"]["price"], 176.54)
        self.assertAlmostEqual(res["saving"], 246.26, places=2)
        self.assertAlmostEqual(res["saving_per_unit"], 24.63, places=2)
        self.assertAlmostEqual(res["saving_pct"], 58.25, places=1)
        self.assertNotIn("Ciprin XR Tablets 500mg", names(res["brands"]))

    def test_ac3_panadol(self):
        res = self.s("Panadol")
        self.assertIsNone(res["saving"])
        self.assertEqual(res["no_saving_reason"], "original_no_strength")
        self.assertIsNone(res["cheapest"])
        self.assertEqual(res["exact"], [res["original"]])
        self.assertTrue(res["comparable"])
        self.assertTrue(all(b["form"] == TABLET and b["release"] == "" for b in res["comparable"]))
        self.assertNotIn("Panadol Extend", names(res["brands"]))

    def test_ac4_panadol_500(self):
        res = self.s("Panadol 500mg")
        self.assertEqual(res["original"]["brand"], "Panadol Tablets 500Mg")
        self.assertEqual(res["original"]["units"], 10)
        self.assertAlmostEqual(res["cheapest"]["price"], 510.09)
        self.assertEqual(res["cheapest"]["pack_size"], "1000's")
        self.assertAlmostEqual(res["saving"], 29.40, places=2)
        self.assertAlmostEqual(res["saving_per_unit"], 2.94, places=2)
        para = next(b for b in res["exact"] if b["brand"].lower() == "paramac tablet" and b["price"] == 260.11)
        self.assertTrue(para["price_flag"])
        self.assertIsNot(res["cheapest"], para)

    def test_ac5_augmentin(self):
        res = self.s("Augmentin")
        self.assertEqual(res["original"]["brand"], "Augmentin Tablet 375Mg")
        self.assertEqual(res["cheapest"]["brand"], "Clavopin Tablet 375mg")
        self.assertAlmostEqual(res["cheapest"]["price"], 258.17)
        self.assertAlmostEqual(res["saving"], 98.12, places=2)
        self.assertTrue(all(b["skey"] == "375mg" for b in res["exact"]))
        self.assertTrue(res["comparable"] and all(b["skey"] != "375mg" for b in res["comparable"]))

    def test_ac6_brufen(self):
        res = self.s("Brufen")
        self.assertEqual(res["no_saving_reason"], "original_no_strength")
        self.assertIn(res["original"], res["exact"])
        res = self.s("Brufen 400mg")
        self.assertEqual(res["original"]["units"], 100)
        self.assertAlmostEqual(res["cheapest"]["price"], 425.11)
        self.assertAlmostEqual(res["saving"], 250.80, places=2)

    def test_ac7_risek(self):
        res = self.s("Risek 40mg")
        self.assertAlmostEqual(res["cheapest"]["price"], 250.0)
        self.assertAlmostEqual(res["cheapest"]["unit_price"], 17.857, places=3)
        self.assertAlmostEqual(res["saving"], 106.0, places=2)
        self.assertEqual(self.s("Risek")["no_saving_reason"], "original_no_strength")

    def test_ac8_glucophage_xr(self):
        res = self.s("Glucophage XR")
        self.assertTrue(all(b["release"] == "ER" for b in res["brands"]))
        self.assertEqual(res["no_saving_reason"], "original_no_strength")
        self.assertIsNone(res["release_notice"])
        res = self.s("Glucophage XR 500mg")
        self.assertEqual(res["original"]["brand"], "Glucophage-Xr Tablets 500Mg")
        self.assertIsNone(res["original"]["units"])
        self.assertEqual(res["no_saving_reason"], "original_no_pack_size")
        self.assertEqual(res["exact"][0]["brand"], "MetBar ER Tablet 500 mg")
        self.assertTrue(all(b["release"] == "ER" and b["skey"] == "500mg" for b in res["exact"]))

    def test_ac14_price_flag_count(self):
        self.assertEqual(sum(r["price_flag"] for r in self.mf.records), 15)

    def test_originals_unchanged(self):
        for q, want in (("Panadol", "Panadol"), ("Augmentin", "Augmentin Tablet 375Mg"),
                        ("Novidat 500mg", "Novidat Tablets 500Mg"), ("Brufen", "Brufen"), ("Risek", "Risek"),
                        ("Glucophage XR", "Glucophage XR")):
            self.assertEqual(self.s(q)["original"]["brand"], want, q)


class RealIN(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mf = real_finder("IN")

    def s(self, q):
        return self.mf.search(q, fetch_info=False)

    def test_kit_has_no_per_tablet_saving(self):
        res = self.s("Glenpristone Kit")
        self.assertIsNone(res["saving"])
        self.assertEqual(res["no_saving_reason"], "original_no_pack_size")

    def test_ac9_dolo(self):
        res = self.s("Dolo 650")
        self.assertEqual(res["original"]["brand"], "Dolo 650 Tablet")
        self.assertEqual(res["cheapest"]["brand"], "Alice 650mg Tablet")
        self.assertAlmostEqual(res["cheapest"]["price"], 3.31)
        self.assertAlmostEqual(res["saving"], 29.31, places=2)
        self.assertTrue(all(b["release"] == "" for b in res["brands"]))

    def test_ac9_crocin_augmentin_pan(self):
        res = self.s("Crocin")
        self.assertEqual(res["original"]["brand"], "Crocin 1000mg Tablet")
        self.assertEqual(res["cheapest"]["brand"], "Pacimol 1000mg Tablet")
        self.assertAlmostEqual(res["cheapest"]["price"], 10.98)
        self.assertAlmostEqual(res["saving"], 22.70, places=2)
        self.assertTrue(res["comparable"])
        res = self.s("Augmentin")
        self.assertEqual(res["original"]["brand"], "Augmentin 375 Tablet")
        self.assertEqual(res["cheapest"]["brand"], "Safclav 250mg/125mg Tablet")
        self.assertAlmostEqual(res["cheapest"]["price"], 31.5)
        self.assertAlmostEqual(res["saving"], 197.50, places=2)
        res = self.s("Pan 40")
        self.assertEqual(res["original"]["brand"], "PAN 40 Tablet")
        penz = next(b for b in res["exact"] if b["brand"] == "Penz 40mg Capsule")
        self.assertTrue(penz["price_flag"])
        self.assertEqual(res["cheapest"]["brand"], "Pds 40mg Tablet")
        self.assertAlmostEqual(res["cheapest"]["price"], 7.36)
        self.assertAlmostEqual(res["saving"], 143.96, places=2)

    def test_ac14_price_flag_count(self):
        n = sum(r["price_flag"] for r in self.mf.records)
        self.assertTrue(259 * 0.85 <= n <= 259 * 1.15, n)


class RealBDUSCA(unittest.TestCase):
    def test_ac10_bangladesh(self):
        mf = real_finder("BD")
        res = mf.search("Napa", fetch_info=False)
        self.assertEqual(res["original"]["brand"], "Napa")
        self.assertEqual(res["original"]["units"], 1)
        self.assertEqual(res["cheapest"]["brand"], "Neopara")
        self.assertAlmostEqual(res["cheapest"]["price"], 0.5)
        self.assertAlmostEqual(res["saving"], 0.70, places=2)
        res = mf.search("Seclo", fetch_info=False)
        self.assertEqual(res["original"]["brand"], "Seclo")
        self.assertEqual(res["cheapest"]["brand"], "Re 40")
        self.assertAlmostEqual(res["cheapest"]["price"], 5.5)
        self.assertAlmostEqual(res["saving"], 3.50, places=2)
        self.assertEqual(sum(r["price_flag"] for r in mf.records), 15)

    def test_ac11_us(self):
        mf = real_finder("US")
        res = mf.search("Tylenol", fetch_info=False)
        self.assertEqual(res["original"]["brand"], "Tylenol 8HR")
        self.assertEqual(res["original"]["release"], "ER")
        self.assertEqual([n.lower() for n in res["release_notice"]["standard"]],
                         ["tylenol extra strength", "tylenol regular strength", "tylenol extra strength caplet"])
        self.assertEqual(res["no_saving_reason"], "no_prices")
        self.assertTrue(res["popular_label"].startswith("Major manufacturers"))
        self.assertIsNone(mf.search("Tylenol 8HR", fetch_info=False)["release_notice"])
        res = mf.search("Advil", fetch_info=False)
        self.assertEqual(res["original"]["brand"], "Advil")
        self.assertEqual(len(res["exact"]), 273)
        self.assertEqual(res["strength"], "200mg")

    def test_ac11_ca(self):
        mf = real_finder("CA")
        self.assertEqual(mf.match("rivasa"), ("brand", "rivasa 80mg croquable - tab"))
        res = mf.search("Lipitor", fetch_info=False)
        self.assertEqual(res["original"]["brand"], "Lipitor")
        self.assertEqual(len(res["exact"]), 23)

    def test_ac12_originals_unchanged(self):
        for cc, q, want in (("IN", "Dolo 650", "Dolo 650 Tablet"), ("IN", "Crocin", "Crocin 1000mg Tablet"),
                            ("IN", "Pan 40", "PAN 40 Tablet"), ("BD", "Napa", "Napa"), ("BD", "Seclo", "Seclo"),
                            ("US", "Tylenol", "Tylenol 8HR"), ("US", "Advil", "Advil"), ("CA", "Lipitor", "Lipitor")):
            self.assertEqual(real_finder(cc).search(q, fetch_info=False)["original"]["brand"], want, (cc, q))


class CliOutput(unittest.TestCase):
    """What the command-line program prints (main.print_results) carries the same wording as the web and Android pages."""

    @staticmethod
    def printed(mf, query):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main.print_results(mf.search(query, fetch_info=False))
        return buf.getvalue()

    def test_saving_and_flagged_price(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg")]
        rows += [row(f"Alt{k}", "Paracetamol", p, "10's", "500mg") for k, p in enumerate([95, 98, 102, 105])]
        rows.append(row("Low", "Paracetamol", 5, "10's", "500mg"))
        with fixture_finder(rows) as mf:
            out = self.printed(mf, "Orig")
        self.assertIn("Exact match", out)
        self.assertIn("POSSIBLE SAVING", out)
        self.assertIn("Cheapest exact match", out)
        self.assertIn("'Alt0'", out)
        self.assertIn("(price may be wrong)", out)
        self.assertIn(main.SAFETY_NOTE, out)

    def test_comparable_tier_and_reason(self):
        rows = [row("Orig", "Paracetamol", 100, "10's"), row("Other500", "Paracetamol", 80, "10's", "500mg"),
                row("Other250", "Paracetamol", 60, "10's", "250mg")]
        with fixture_finder(rows) as mf:
            out = self.printed(mf, "Orig")
        self.assertIn("Comparable - check with a pharmacist", out)
        self.assertIn(NO_SAVING_REASONS["original_no_strength"], out)
        self.assertNotIn("POSSIBLE SAVING", out)
        self.assertIn(main.SAFETY_NOTE, out)

    def run_cli(self, typed):
        """main.main() with scripted input, a stub pool serving a small fixture finder (no data files, no network)."""
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("Alt", "Paracetamol", 90, "10's", "500mg")]
        buf = io.StringIO()
        with fixture_finder(rows) as mf, tempfile.TemporaryDirectory() as tmp:
            mf.drug_info = main.DrugInfoFetcher(online=False, cache_path=os.path.join(tmp, "cache.json"))

            class Pool:
                def __init__(self, online=True):
                    pass

                def get(self, country):
                    return mf

            with mock.patch.object(main, "FinderPool", Pool), mock.patch.object(main, "banner"), \
                    mock.patch("builtins.input", side_effect=typed), contextlib.redirect_stdout(buf):
                main.main()
        return buf.getvalue()

    def test_cli_loop_country_and_quit(self):
        out = self.run_cli(["country ZZ", "zzqqxx", "q"])
        self.assertIn("Available:", out)                                  # an unknown country is refused
        self.assertIn("No medicine found matching 'zzqqxx'", out)
        self.assertIn("Goodbye", out)

    def test_cli_ends_on_end_of_input(self):
        self.assertIn("Goodbye", self.run_cli(EOFError))


if __name__ == "__main__":
    unittest.main()
