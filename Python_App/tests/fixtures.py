"""Shared helpers for the tests: synthetic country data and a cache of real finders. No network."""
import contextlib
import csv
import os
import sys
import tempfile

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import main  # noqa: E402
from drug_knowledge import normalize_generic  # noqa: E402

COLUMNS = ["brand", "generic", "gkey", "manufacturer", "pack", "strength", "skey", "form",
           "price", "status", "official", "source"]


def row(brand, generic, price=10.0, pack="10's", strength="", skey="", form=None, status="in_stock", maker="Acme",
        source="drap.gov.pk"):
    """One synthetic data row; the form is worked out like build_data.py does unless given.
    The default source is DRAP because what a pack text means (units per price) depends on the source."""
    return {"brand": brand, "generic": generic, "gkey": normalize_generic(generic), "manufacturer": maker,
            "pack": pack, "strength": strength, "skey": skey or strength.lower(),
            "form": form or main.dosage_form(brand, pack), "price": "" if price is None else price,
            "status": status, "official": 0, "source": source}


def write_fixture(directory, rows, cc="PK"):
    with open(os.path.join(directory, f"{cc}.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)


@contextlib.contextmanager
def fixture_finder(rows, cc="PK"):
    """A MedicineFinder over `rows` (data/<cc>.csv is redirected to a temporary folder)."""
    old = main.DATA_DIR
    with tempfile.TemporaryDirectory() as tmp:
        write_fixture(tmp, rows, cc)
        main.DATA_DIR = tmp
        try:
            yield main.MedicineFinder(cc, online=False)
        finally:
            main.DATA_DIR = old


_REAL = {}


def real_finder(cc):
    """One real MedicineFinder per country and process (loading IN takes ~15 s)."""
    if cc not in _REAL:
        _REAL[cc] = main.MedicineFinder(cc, online=False)
    return _REAL[cc]


# --- texts for main.as_points (test_drug_info.py) and the JavaScript copy of it (test_js_runtime.py) ---
_LONG = ("Take care with this medicine. " * 8).strip()   # 239 characters, sentences
EDGE_TEXTS = [
    None, "", "\n", "   ", ":", "- ", "-", "- :", "Heading:", "Heading:\n- a\n- b", "- a\n- b",
    "Heading:\n- a\nplain line after the list\n- b",
    "Heading:\nplain only\nplain two", "Heading:\n- a\nPlain:\n- b", "A:\n- a\n\n\n- b\nB:",
    "x" * 79 + ":", "x" * 80 + ":", "x" * 81 + ":", "\U0001F600" * 80 + ":", "\U0001F600" * 81 + ":",
    "y" * 200, "y" * 201, "A " + "z" * 197 + " B", "\U0001F600" * 200, "\U0001F600" * 201,
    "\U0001F600" * 100 + "." + " " + "A" * 99 + " tail",
    ("Aaa bbb. " * 30).strip(), _LONG, _LONG + "\n- " + _LONG, "One. two. Three! (four) Five?",
    "Short. Sentence.", "a.\u00a0B" + "c" * 200, "t\r\n- a\r\n- b\r", "\u00a0- a\u00a0", "\u2003* b\u3000",
    "\ufeff- bom", "\u2028- ls\u2029- ps", "\x85- nel", "\u200b- zwsp", "\u2022 dot\n\u2022 dot2", "* star\n  *  star2",
    "- - nested\n  - deeper", "Head:\n  - a\n\tb", "H1:\nH2:\n- a", "- Heading:\n- a", "Uses:\n- a\n- b\nMore text here.",
    "Side effects <script>alert(1)</script> \" & '", "tab\tinside\tline", "vt\x0bline\x0cff",
]


def fuzz_texts(count=600, seed=9):
    """Random text from the characters that matter to main.as_points (bullets, colons, sentence ends, white space)."""
    import random
    rnd = random.Random(seed)
    alphabet = (["a", "b", "Z", "A", "(", ".", "!", "?", ":", "-", "*", "\u2022", " ", " ", "\n", "\n", "\t", "\r",
                 "\u00a0", "\u2028", "\ufeff", "\x85", "\u3000", "1", "\U0001F600", "\u200b"])
    out = []
    for _ in range(count):
        n = rnd.choice([5, 20, 60, 120, 260, 400])
        out.append("".join(rnd.choice(alphabet) for _ in range(n)))
    return out


def points_corpus():
    """Curated texts, label-like texts (as the drug-information fetcher cleans them), edge cases."""
    from drug_knowledge import CURATED
    texts = [t for v in CURATED.values() for t in v.values() if isinstance(t, str)]
    raw = ["1 INDICATIONS AND USAGE Foo is indicated for glycemic control ( 1.1 ). It is also used for X. Y is another use.",
           "6 ADVERSE REACTIONS Diarrhea and nausea were common ( 6.1 ). " + "Headache was reported in some patients. " * 8,
           "5 WARNINGS AND PRECAUTIONS 5.1 Hepatotoxicity Liver injury has been reported ( 5.1 ). Stop use if signs appear.",
           "Warnings Do not use in children under 6 Ask a doctor before use if you have glaucoma Stop use and ask a "
           "doctor if you have a rash If pregnant or breast-feeding, ask a health professional before use."]
    texts += [t for t in (main.DrugInfoFetcher._clean_fda_text(r) for r in raw) if t]
    return texts + EDGE_TEXTS + fuzz_texts()

