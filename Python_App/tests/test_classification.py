import unittest

import fixtures  # noqa: F401  (sets sys.path)
from main import release_type, route_of

T, L, I, D = "Tablet/Capsule", "Liquid", "Injection", "Drops"


class Release(unittest.TestCase):
    def check(self, cases):
        for brand, pack, form, want in cases:
            self.assertEqual(release_type(brand, pack, form), want, (brand, pack, form))

    def test_extended(self):
        self.check([
            ("Glucophage XR", "", T, "ER"),
            ("Glucophage-XR", "", T, "ER"),
            ("Betaloc Zok", "", T, "ER"),
            ("Panadol Extend", "", T, "ER"),
            ("Halotec Depot Injection", "", I, "ER"),
            ("Zoladex LA 10.8mg Injection", "", I, "ER"),
            ("Adalat LA", "", T, "ER"),
            ("Glycomet 500", "strip of 10 tablet sr", T, "ER"),
            ("Metformin", "tablet, extended release", T, "ER"),
            ("Diltiazem CD Retard", "", T, "ER"),
            ("Isoptin Continus", "", T, "ER"),
        ])

    def test_delayed(self):
        self.check([
            ("Epilim EC 200mg", "", T, "DR"),
            ("Diclofenac Sodium Delayed Release", "", T, "DR"),
            ("PR 5mg Tablet DR", "", T, "DR"),
            ("Omeprazole", "capsule, delayed release", T, "DR"),
            ("Aspirin Enteric Coated", "", T, "DR"),
        ])

    def test_er_wins_over_dr(self):
        self.assertEqual(release_type("Foo XR", "delayed release", T), "ER")

    def test_not_markers(self):
        self.check([
            ("Ganaton OD", "", T, ""),
            ("CEF-OD DS", "", T, ""),
            ("La'pen Injection", "", I, ""),
            ("LA-Bis Tablet", "", T, ""),
            ("Er-Tab", "", T, ""),
            ("EC Kare", "", T, ""),
            ("Dr. Koff", "", L, ""),
            ("DR Best Paracetamol", "", L, ""),
            ("Easkof-LA Syrup", "", L, ""),
            ("Benadryl DR Syrup", "", L, ""),
            ("De La Cruz", "", "Cream/Gel", ""),
            ("Aerocast", "", T, ""),
            ("Contine", "", T, ""),
            ("Metoprolong", "", T, ""),
            ("Aslow-81", "", T, ""),
            ("Dolo 650 MD", "", T, ""),
            ("Nexpro Xt", "", T, ""),
        ])

    def test_injection_only_la(self):
        self.assertEqual(release_type("Foo XR Injection", "", I), "")
        self.assertEqual(release_type("Foo LAR", "", I), "ER")

    def test_forms_without_release(self):
        for form in ("Cream/Gel", "Topical", "Drops", "Nasal spray", "Inhaler", "Patch"):
            self.assertEqual(release_type("Foo extended release", "", form), "", form)

    def test_missing_pack(self):
        self.assertEqual(release_type("Foo SR", None, T), "ER")
        self.assertEqual(release_type("Foo SR", float("nan"), T), "ER")


class Route(unittest.TestCase):
    def check(self, cases):
        for brand, pack, generic, form, want in cases:
            self.assertEqual(route_of(brand, pack, generic, form), want, (brand, pack, generic, form))

    def test_routes(self):
        self.check([
            ("Eye Ointment", "", "Chloramphenicol", D, "eye"),
            ("Ciptoc Eye/Ear Drops", "", "Ciprofloxacin", D, "eye/ear"),
            ("Clotrimazole (Ear drop)", "", "Clotrimazole", D, "ear"),
            ("Hexiclear Plus Mouth Wash", "", "Chlorhexidine", D, "mouth"),
            ("Daktarin Oral Gel", "", "Miconazole", "Cream/Gel", "mouth"),
            ("Suscard buccal", "", "Glyceryl trinitrate", T, "mouth"),
            ("Gynosporin Vaginal Tablets", "", "Neomycin", T, "vaginal"),
            ("Kleen Enema", "", "Sodium phosphate", L, "rectal"),
            ("Baby Powder", "Dusting Powder", "Zinc", "Sachet", "skin"),
            ("Nasoclear Nasal", "", "Saline", D, "nasal"),
        ])

    def test_unmarked(self):
        self.check([
            ("Paracet Drops", "", "Paracetamol", D, ""),
            ("Correctal Drop", "", "Paracetamol", D, ""),
            ("Ocuvite Eye", "", "Lutein", T, ""),
            ("Childrens Stuffy Nose", "", "Paracetamol", L, ""),
            ("Pedialyte (bubble gum)", "", "Electrolytes", L, ""),
            ("Infants' Tylenol Sore Throat", "", "Acetaminophen", D, ""),
            ("Plain Eye Tablet", "", "Vitamin A", T, ""),
        ])

    def test_form_gates(self):
        for form in ("Injection", "Inhaler", "Nasal spray", "Patch"):
            self.assertEqual(route_of("Eye Ear Nasal", "", "", form), "", form)


if __name__ == "__main__":
    unittest.main()
