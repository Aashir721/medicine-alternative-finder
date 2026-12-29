import ast
import os
import unittest

import fixtures  # noqa: F401  (sets sys.path)
import build_data
import drug_knowledge
from drug_knowledge import compat_key, get_curated, normalize_generic
from main import dosage_form

FORMS = {"Inhaler", "Injection", "Drops", "Nasal spray", "Patch", "Suppository", "Cream/Gel", "Sachet",
         "Liquid", "Topical", "Tablet/Capsule", "Other"}


class NormalizeGeneric(unittest.TestCase):
    def test_synonyms(self):
        self.assertEqual(normalize_generic("Acetaminophen"), "paracetamol")
        self.assertEqual(normalize_generic("Amoxycillin"), "amoxicillin")
        self.assertEqual(normalize_generic("Co-Amoxiclav"), "amoxicillin/clavulanate")

    def test_combinations_sorted(self):
        self.assertEqual(normalize_generic("Clavulanate + Amoxicillin"), "amoxicillin/clavulanate")
        self.assertEqual(normalize_generic("Amoxicillin / Clavulanic Acid"), "amoxicillin/clavulanate")

    def test_salts_still_stripped_by_default(self):
        self.assertEqual(normalize_generic("Ciprofloxacin HCl"), "ciprofloxacin")
        self.assertEqual(normalize_generic("Metoprolol Succinate"), "metoprolol")
        self.assertEqual(normalize_generic("Diclofenac Potassium"), "diclofenac")
        self.assertEqual(normalize_generic("Dexamethasone Sodium Phosphate"), "dexamethasone")

    def test_minerals_unchanged(self):
        self.assertEqual(normalize_generic("Potassium Chloride"), "potassium chloride")
        self.assertEqual(normalize_generic("Sodium Valproate"), "sodium valproate")
        self.assertEqual(compat_key("Potassium Chloride"), "potassium chloride")
        self.assertEqual(compat_key("Sodium Valproate"), "sodium valproate")


class CompatKey(unittest.TestCase):
    def test_kept_salts(self):
        cases = {
            "Dexamethasone Sodium Phosphate": "dexamethasone phosphate",
            "Dexamethasone": "dexamethasone",
            "Hydrocortisone Sodium Succinate": "hydrocortisone succinate",
            "Hydrocortisone Acetate": "hydrocortisone acetate",
            "Metoprolol": "metoprolol",
            "Metoprolol Tartrate": "metoprolol tartrate",
            "Metoprolol Succinate": "metoprolol succinate",
            "Diclofenac Potassium": "diclofenac potassium",
            "Diclofenac Sodium": "diclofenac sodium",
            "Diclofenac": "diclofenac",
            "Methylprednisolone Acetate": "methylprednisolone acetate",
            "Prednisolone Sodium Phosphate": "prednisolone phosphate",
            "Phenytoin Sodium": "phenytoin sodium",
            "Telmisartan/Metoprolol Succinate": "metoprolol succinate/telmisartan",
            "Ciprofloxacin HCl": "ciprofloxacin",
        }
        for name, key in cases.items():
            self.assertEqual(compat_key(name), key, name)

    def test_default_output_unchanged_for_every_kept_ingredient(self):
        for base in drug_knowledge._KEEP_SALTS:
            for salt in drug_knowledge._KEEP_SALTS[base]:
                self.assertEqual(normalize_generic(f"{base} {salt}"), base)


class Strengths(unittest.TestCase):
    def test_grams_to_mg(self):
        self.assertEqual(build_data.strengths("Ciprofloxacin 1g"), ("1g", "1000mg"))

    def test_volume_only_is_no_strength(self):
        self.assertEqual(build_data.strengths("Syrup 125ml"), ("", ""))

    def test_leading_dot(self):
        self.assertEqual(build_data.strengths("Tab .5mg"), ("0.5mg", "0.5mg"))

    def test_combination(self):
        self.assertEqual(build_data.strengths("Amoxycillin (500mg) / Clavulanic Acid (125 mg)"),
                         ("500mg/125mg", "500mg/125mg"))


class DosageForm(unittest.TestCase):
    def test_examples(self):
        self.assertEqual(dosage_form("Panadol", "2x10's"), "Tablet/Capsule")
        self.assertEqual(dosage_form("Ciptoc Eye/Ear Drops", ""), "Drops")
        self.assertEqual(dosage_form("Halotec Depot Injection", ""), "Injection")
        self.assertEqual(dosage_form("Calpol", None), "Other")

    def test_always_one_of_twelve_classes(self):
        for brand, pack in (("X", "nan"), ("Syp", "60ml"), ("Cream", "15g"), ("Nasal", ""), ("Patch", "5's")):
            self.assertIn(dosage_form(brand, pack), FORMS)


class Curated(unittest.TestCase):
    def test_no_duplicate_keys_in_literal(self):
        path = os.path.join(fixtures.APP_DIR, "drug_knowledge.py")
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        literal = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                       and any(getattr(t, "id", "") == "CURATED" for t in n.targets))
        keys = [k.value for k in literal.keys]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(drug_knowledge.CURATED), 45)

    def test_instruction_style_curated_lines_removed(self):
        # Prompt 4 (PO-6): the app gives no advice of its own; these lines were deleted, nothing was added.
        text = " ".join(str(v) for entry in drug_knowledge.CURATED.values() for v in entry.values())
        for gone in ("Avoid in children & pregnant women", "Pregnancy-related (morning sickness)",
                     "Short-term use only", "(take with food)"):
            self.assertNotIn(gone, text)

    def test_atorvastatin_entry_kept(self):
        self.assertIn("Nasopharyngitis", get_curated("atorvastatin")["side_effects"])


if __name__ == "__main__":
    unittest.main()
