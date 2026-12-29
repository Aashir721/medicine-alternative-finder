import unittest

from fixtures import fixture_finder, row

ROWS = [
    row("Panadol 500mg Tablets", "Paracetamol", 20, "10x10's", "500mg"),
    row("Calpol", "Paracetamol", 30, "100ml", form="Liquid"),
    row("Dolo 650 Tablet", "Paracetamol", 25, "15's", "650mg"),
    row("Dolo Drops", "Paracetamol", 40, "15ml", form="Drops"),
    row("Augmentin 625mg Tablet", "Amoxicillin/Clavulanate", 300, "6's", "625mg"),
    row("Novidat Tablets 500Mg", "Ciprofloxacin HCl", 250, "10's", "500mg"),
    row("Zingcef S Injection", "Cefoperazone/Sulbactam", 900, "1 vial", form="Injection"),
    row("Risek Capsule", "Omeprazole", 120, "14's"),
    row("Brufen Syrup", "Ibuprofen", 80, "120ml", form="Liquid"),
    row("Brufen Tablet", "Ibuprofen", 60, "20's"),
]


class Matching(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cm = fixture_finder(ROWS)
        cls.mf = cm.__enter__()
        cls._cm = cm

    @classmethod
    def tearDownClass(cls):
        cls._cm.__exit__(None, None, None)

    def test_exact_brand(self):
        self.assertEqual(self.mf.match("Calpol"), ("brand", "calpol"))

    def test_exact_generic(self):
        self.assertEqual(self.mf.match("paracetamol"), ("generic", "paracetamol"))

    def test_synonym(self):
        self.assertEqual(self.mf.match("Acetaminophen"), ("generic", "paracetamol"))
        self.assertEqual(self.mf.match("co-amoxiclav"), ("generic", "amoxicillin/clavulanate"))

    def test_salt_name(self):
        self.assertEqual(self.mf.match("ciprofloxacin hydrochloride"), ("generic", "ciprofloxacin"))

    def test_base_name_prefers_tablet(self):
        self.assertEqual(self.mf.match("dolo"), ("brand", "dolo 650 tablet"))
        self.assertEqual(self.mf.match("brufen"), ("brand", "brufen tablet"))

    def test_prefix(self):
        self.assertEqual(self.mf.match("augm"), ("brand", "augmentin 625mg tablet"))

    def test_word_prefix(self):
        self.assertEqual(self.mf.match("625mg"), ("brand", "augmentin 625mg tablet"))

    def test_multi_word(self):
        self.assertEqual(self.mf.match("novidat 500mg"), ("brand", "novidat tablets 500mg"))

    def test_typo(self):
        self.assertEqual(self.mf.match("panadl"), ("brand", "panadol 500mg tablets"))
        self.assertEqual(self.mf.match("paracetamoll"), ("generic", "paracetamol"))

    def test_no_match(self):
        self.assertIsNone(self.mf.match("zzqqxx"))
        self.assertIsNone(self.mf.match(""))

    def test_suggestions_at_most_five(self):
        sug = self.mf.suggestions("dolx", 5)
        self.assertTrue(0 < len(sug) <= 5)
        self.assertLessEqual(len(self.mf.suggestions("a", 5)), 5)
        self.assertEqual(self.mf.suggestions(""), [])


if __name__ == "__main__":
    unittest.main()
