import unittest

from fixtures import fixture_finder, real_finder, row
from drug_knowledge import normalize_generic
from main import COUNTRIES


def names(res):
    return [b["brand"] for b in res["brands"]]


class SyntheticFilters(unittest.TestCase):
    def test_release_like_for_like(self):
        rows = [
            row("Glucophage XR", "Metformin", 100, "10's", "500mg"),
            row("MetBar ER Tablet", "Metformin", 50, "10's", "500mg"),
            row("Slow Met SR", "Metformin", 60, "10's", "500mg"),
            row("Xormet", "Metformin", 20, "10's", "500mg"),
            row("Glucophage", "Metformin", 30, "10's", "500mg"),
            row("Metformin Delayed Release", "Metformin", 10, "10's", "500mg"),
        ]
        with fixture_finder(rows) as mf:
            res = mf.search("Glucophage XR", fetch_info=False)
            self.assertEqual(res["release"], "ER")
            self.assertEqual(sorted(names(res)), ["Glucophage XR", "MetBar ER Tablet", "Slow Met SR"])
            self.assertEqual(res["cheapest"]["brand"], "MetBar ER Tablet")
            self.assertAlmostEqual(res["saving"], 50)
            res = mf.search("Xormet", fetch_info=False)
            self.assertEqual(res["release"], "")
            self.assertEqual(sorted(names(res)), ["Glucophage", "Xormet"])
            self.assertEqual(res["cheapest"]["brand"], "Xormet")

    def test_delayed_kept_apart(self):
        rows = [row("Epilim EC 200mg", "Valproate", 90, "10's", "200mg"),
                row("Valpro DR", "Valproate", 70, "10's", "200mg"),
                row("Valpro", "Valproate", 20, "10's", "200mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Epilim EC 200mg", fetch_info=False)
            self.assertEqual(res["release"], "DR")
            self.assertEqual(sorted(names(res)), ["Epilim EC 200mg", "Valpro DR"])

    def test_route_eye_and_ear(self):
        rows = [
            row("Cipro Eye Drops", "Ciprofloxacin", 100, "5ml", form="Drops"),
            row("Cipro Eye Ointment", "Ciprofloxacin", 90, "5g", form="Drops"),
            row("Cipro Ear Drops", "Ciprofloxacin", 50, "5ml", form="Drops"),
            row("Cipro Drops", "Ciprofloxacin", 30, "5ml", form="Drops"),
            row("Cipro Eye/Ear Drops", "Ciprofloxacin", 20, "5ml", form="Drops"),
        ]
        with fixture_finder(rows) as mf:
            res = mf.search("Cipro Eye Drops", fetch_info=False)
            self.assertEqual(res["route"], "eye")
            self.assertEqual(sorted(names(res)), ["Cipro Eye Drops", "Cipro Eye Ointment"])
            res = mf.search("Cipro Ear Drops", fetch_info=False)
            self.assertEqual(res["route"], "ear")
            self.assertEqual(names(res), ["Cipro Ear Drops"])

    def test_salts_not_mixed(self):
        rows = [
            row("Betaloc ZOK", "Metoprolol Succinate", 100, "10's", "50mg"),
            row("Metoprolol S ER", "Metoprolol Succinate", 60, "10's", "50mg"),
            row("Lopressor", "Metoprolol Tartrate", 40, "10's", "50mg"),
            row("Mepro", "Metoprolol Tartrate", 30, "10's", "50mg"),
            row("Voltaren Rapid", "Diclofenac Potassium", 50, "10's", "50mg"),
            row("Voltaren", "Diclofenac Sodium", 45, "10's", "50mg"),
            row("Dicloran", "Diclofenac Sodium", 25, "10's", "50mg"),
        ]
        with fixture_finder(rows) as mf:
            res = mf.search("Lopressor", fetch_info=False)
            self.assertEqual(sorted(names(res)), ["Lopressor", "Mepro"])
            self.assertEqual(res["salt"], "metoprolol tartrate")
            res = mf.search("Betaloc ZOK", fetch_info=False)
            self.assertEqual(sorted(names(res)), ["Betaloc ZOK", "Metoprolol S ER"])
            res = mf.search("Voltaren", fetch_info=False)
            self.assertEqual(sorted(names(res)), ["Dicloran", "Voltaren"])

    def test_generic_salt_query(self):
        rows = [
            row("Betaloc ZOK", "Metoprolol Succinate", 100, "10's", "50mg"),
            row("Lopressor", "Metoprolol Tartrate", 40, "10's", "50mg"),
            row("Metop", "Metoprolol", 20, "10's", "50mg"),
        ]
        with fixture_finder(rows) as mf:
            res = mf.search("metoprolol succinate", fetch_info=False)
            self.assertEqual(names(res), ["Betaloc ZOK"])
            self.assertEqual(res["salt"], "metoprolol succinate")
            self.assertTrue(all(b["ckey"] == "metoprolol succinate" for b in res["brands"]))
            res = mf.search("metoprolol", fetch_info=False)
            self.assertEqual(len(res["brands"]), 3)
            self.assertIsNone(res["salt"])
            self.assertIsNone(res["original"])
            self.assertIsNone(res["saving"])
            res = mf.search("metoprolol tartrate", fetch_info=False)
            self.assertEqual(names(res), ["Lopressor"])

    def test_generic_salt_without_rows_lists_everything(self):
        rows = [row("Voltaren", "Diclofenac Sodium", 45, "10's", "50mg"),
                row("Dicloran", "Diclofenac", 25, "10's", "50mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("diclofenac potassium", fetch_info=False)
            self.assertEqual(len(res["brands"]), 2)
            self.assertIsNone(res["salt"])

    def test_generic_search_lists_all_classes(self):
        rows = [row("Foo XR", "Metformin", 50, "10's", "500mg"), row("Foo", "Metformin", 20, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("metformin", fetch_info=False)
            self.assertEqual(len(res["brands"]), 2)
            self.assertIsNone(res["release"])
            self.assertIsNone(res["saving"])

    def test_empty_pool_falls_back_to_original_only(self):
        rows = [row("Foo", "Metformin", 20, "10's", "500mg"), row("Bar", "Metformin", 30, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            orig = dict(mf.brand_index["foo"], release="DR")
            res = mf.alternatives("metformin", orig, fetch_info=False)
            self.assertEqual(res["brands"], [orig])

    def test_out_of_stock_hidden_with_fallback(self):
        rows = [
            row("Orig XR", "Metformin", 100, "10's", "500mg"),
            row("Cheap XR", "Metformin", 10, "10's", "500mg", status="out_of_stock"),
            row("Mid XR", "Metformin", 60, "10's", "500mg"),
        ]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig XR", fetch_info=False)
            self.assertTrue(res["only_in_stores"])
            self.assertEqual(names(res), ["Mid XR", "Orig XR"])
            self.assertEqual(res["cheapest"]["brand"], "Mid XR")
            self.assertAlmostEqual(res["saving"], 40)
        rows = [row("A XR", "Metformin", 100, "10's", "500mg", status="out_of_stock"),
                row("B XR", "Metformin", 10, "10's", "500mg", status="out_of_stock"),
                row("C", "Metformin", 5, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("A XR", fetch_info=False)
            self.assertEqual(names(res), ["B XR", "A XR"])   # all out of stock: all are shown

    def test_strength_filter_still_applies(self):
        rows = [row("Dolo 500", "Paracetamol", 10, "10's", "500mg"), row("Pan 500", "Paracetamol", 8, "10's", "500mg"),
                row("Dolo 650", "Paracetamol", 5, "10's", "650mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Dolo 500", fetch_info=False)
            self.assertEqual(sorted(names(res)), ["Dolo 500", "Pan 500"])
            self.assertEqual(res["strength"], "500mg")


class RealPK(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mf = real_finder("PK")

    def test_ac2_glucophage_xr(self):
        res = self.mf.search("Glucophage XR", fetch_info=False)
        self.assertEqual(res["original"]["release"], "ER")
        self.assertEqual(res["release"], "ER")
        self.assertGreater(len(res["brands"]), 1)
        self.assertTrue(all(b["release"] == "ER" for b in res["brands"]))
        self.assertNotIn("Xormet", names(res))
        # Changed in Prompt 3: the original has no strength in the data, so no exact match can be confirmed and
        # no saving is shown (it used to compare against the cheapest pack price of any strength).
        self.assertIsNone(res["saving"])
        self.assertEqual(res["no_saving_reason"], "original_no_strength")

    def test_ac4_novidat(self):
        res = self.mf.search("Novidat 500mg", fetch_info=False)
        self.assertTrue(all(b["release"] == "" and b["route"] == "" for b in res["brands"]))
        self.assertNotIn("Ciprin XR Tablets 500mg", names(res))
        self.assertEqual(res["cheapest"]["brand"], "Ciloxon 500mg tablets")
        self.assertAlmostEqual(res["cheapest"]["price"], 176.54)
        self.assertAlmostEqual(res["saving"], 246.26, places=2)

    def test_ac5_panadol(self):
        res = self.mf.search("Panadol", fetch_info=False)
        # Changed in Prompt 3 (now AC3): the old Rs 28.64 compared a 1-tablet pack with a 10-tablet strip, and the
        # original has no strength, so no saving is shown; other strengths are "comparable" only.
        self.assertIsNone(res["saving"])
        self.assertIsNone(res["cheapest"])
        self.assertEqual(res["no_saving_reason"], "original_no_strength")
        self.assertEqual(res["exact"], [res["original"]])
        self.assertTrue(res["comparable"])
        self.assertNotIn("Panadol Extend", names(res))

    def test_ac6_otoflox_is_ear(self):
        res = self.mf.search("Otoflox", fetch_info=False)
        self.assertTrue(res["brands"])
        self.assertTrue(all(b["route"] == "ear" for b in res["brands"]))


class RealIN(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mf = real_finder("IN")

    def test_ac3_glycomet_sr(self):
        res = self.mf.search("Glycomet SR 500", fetch_info=False)
        self.assertGreater(len(res["brands"]), 1)
        self.assertTrue(all(b["release"] == "ER" for b in res["brands"]))
        self.assertNotIn("Metbetic Tablet", names(res))

    def test_ac5_dolo_650(self):
        res = self.mf.search("Dolo 650", fetch_info=False)
        self.assertEqual(res["cheapest"]["brand"], "Alice 650mg Tablet")
        self.assertAlmostEqual(res["cheapest"]["price"], 3.31)
        # Changed in Prompt 3: saving is per tablet x the original's 15 tablets (29.31), not pack price minus pack
        # price (30.96, which compared a strip of 15 with a strip of 10).
        self.assertAlmostEqual(res["saving"], 29.31, places=2)
        self.assertTrue(all(b["release"] == "" for b in res["brands"]))


class AllCountries(unittest.TestCase):
    def test_gkey_matches_normalize_generic(self):
        for cc in COUNTRIES:
            mf = real_finder(cc)
            stale = sum(1 for g, k in zip(mf.df["generic"], mf.df["gkey"]) if normalize_generic(g) != k)
            self.assertEqual(stale, 0, cc)

    def test_every_form_is_one_of_twelve(self):
        classes = {"Inhaler", "Injection", "Drops", "Nasal spray", "Patch", "Suppository", "Cream/Gel", "Sachet",
                   "Liquid", "Topical", "Tablet/Capsule", "Other"}
        for cc in COUNTRIES:
            self.assertLessEqual(set(real_finder(cc).df["form"]), classes, cc)


if __name__ == "__main__":
    unittest.main()
