"""Medicine Alternative Finder - search engine + command-line interface.

Finds cheaper (or other) brands with the same active ingredients, per country.

Run:
    python main.py            # interactive CLI   (type: country IN  to switch country)
    python main.py --dark     # CLI with colours
    python main.py web        # web interface on http://127.0.0.1:5000
"""
import bisect
import datetime
import html
import io
import json
import math
import os
import re
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from drug_knowledge import _MINERALS, _SALTS, compat_key, get_curated, normalize_generic

if sys.stdout and getattr(sys.stdout, "encoding", None) and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

DARK_MODE = "--dark" in sys.argv or "-d" in sys.argv
for _flag in ("--dark", "-d"):
    while _flag in sys.argv:
        sys.argv.remove(_flag)

if os.name == "nt":
    os.system("")  # enable ANSI escape codes on Windows terminals

C = lambda c, t: f"\033[{c}m{t}\033[0m" if DARK_MODE else str(t)
B = lambda t: C("1", t)
G = lambda t: C("92", t)
Y = lambda t: C("93", t)
R = lambda t: C("91", t)
M = lambda t: C("95", t)
BL = lambda t: C("94", t)
D = lambda t: C("90", t)

if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
    DRUG_CACHE = os.path.join(os.path.expanduser("~"), ".altmed_cache.json")
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DRUG_CACHE = os.path.join(BASE_DIR, "drug_info_cache.json")
DATA_DIR = os.path.join(BASE_DIR, "data")

# Countries the app can serve (data/<code>.csv, made by build_data.py). "per": what a price is for.
COUNTRIES = {
    "PK": {"name": "Pakistan", "currency": "Rs"},
    "IN": {"name": "India", "currency": "₹"},
    "BD": {"name": "Bangladesh", "currency": "৳", "per": "unit"},   # MedEx lists unit prices
    "US": {"name": "United States", "currency": "$"},
    "CA": {"name": "Canada", "currency": "CA$"},
}
DEFAULT_COUNTRY = "PK"


def available_countries():
    return [cc for cc in COUNTRIES if os.path.exists(os.path.join(DATA_DIR, f"{cc}.csv"))]


# Drug information: sections shown and where the text came from (also used by the web page and the Android page).
# The text of a section is quoted from its source; the app never writes dosage or advice text of its own.
INFO_SECTIONS = (("About", "about_text"), ("Uses", "uses"), ("Side effects", "side_effects"),
                 ("Warnings", "warnings"), ("Precautions", "precautions"),
                 ("Pregnancy and breastfeeding", "pregnancy"))
INFO_KEY_SECTIONS = ("Uses", "Side effects")   # shown first, as points, on the web and Android pages
# Shown only when the profile age matches (child: under 12, older: 65 and over); see static/profile.js.
INFO_AGE_SECTIONS = (("Children - from the label", "child_use", "child"),
                     ("Older adults - from the label", "older_use", "older"))
INFO_SOURCES = {
    "curated": "Summary written for this app (not a full product label; no per-entry citation)",
    "fda": "US FDA drug label (openFDA)",
    "medlineplus": "MedlinePlus, US National Library of Medicine",
    "wikipedia": "Wikipedia (supplementary general information, not medical advice)",
}
INFO_LINK_LABELS = {"fda": "Full label (DailyMed)", "medlineplus": "MedlinePlus page", "wikipedia": "Wikipedia page"}
SAFETY_NOTE = "Check with a pharmacist or doctor before switching. Never stop or change a prescribed medicine on your own."
INFO_TEXT = {
    "pregnancy_reminder": "If you are pregnant or breastfeeding, ask a doctor or pharmacist before taking or switching "
                          "any medicine.",
    "pregnancy_reminder_label": "General reminder - not information about this medicine",
    "offline": "Not available offline: warnings, precautions and pregnancy information from the product label need an "
               "internet connection the first time.",
    "none": "No information for this medicine was found in US FDA labels, MedlinePlus or Wikipedia.",
    "no_label": "No US FDA label was found for this medicine, so label warnings and precautions are not shown. "
                "Read the leaflet in the pack or ask a pharmacist.",
    "combo": "Shown for {name} only - one ingredient of this combination, not the whole combination.",
    "shown_for": "Shown for: {name}",
    "route_mismatch": "This label is for the {route} form; your medicine is a {form}. Warnings can differ between "
                      "forms - ask a pharmacist.",
    "loading": "Looking up label information online...",
}
# Cache of online answers (same in both apps): version, days before a miss / a partial answer is retried,
# days before an answer is refreshed, most entries kept, longest text of one section part.
INFO_CFG = {"version": 3, "miss_retry_days": 7, "max_age_days": 180, "max_entries": 100, "section_max": 2000,
            "cache_keys": ["v", "t", "fetched", "about", "sections", "sources", "links", "fda", "retry", "none"]}
CACHE_KEYS = tuple(INFO_CFG["cache_keys"])
DAILYMED = "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid="

# openFDA label fields -> app sections. A section is a list of parts [heading or None, [fields]]; in a part the
# first field with text wins, parts are joined by a line break. "@8.N" = the excerpt of use_in_specific_populations
# that starts at section 8.N. the label's dosage section is never used (the app shows no dose).
FDA_SECTIONS = {
    "uses": [[None, ["indications_and_usage", "purpose"]]],
    "side_effects": [[None, ["adverse_reactions"]]],
    "warnings": [["Boxed warning", ["boxed_warning"]], [None, ["warnings_and_cautions", "warnings"]]],
    "precautions": [["Contraindications (do not use)", ["contraindications"]],
                    [None, ["general_precautions", "precautions"]], [None, ["do_not_use"]], [None, ["ask_doctor"]],
                    [None, ["ask_doctor_or_pharmacist"]], [None, ["when_using"]], [None, ["stop_use"]],
                    [None, ["keep_out_of_reach_of_children"]]],
    "pregnancy": [["Pregnancy", ["pregnancy", "@8.1"]], ["Breastfeeding", ["nursing_mothers", "@8.2"]],
                  [None, ["pregnancy_or_breast_feeding"]]],
    "child_use": [[None, ["pediatric_use", "@8.4"]]],
    "older_use": [[None, ["geriatric_use", "@8.5"]]],
}
# OTC labels repeat these fields inside `warnings`; they are cut out of it so nothing is shown twice.
FDA_OTC_SUBSECTIONS = ["do_not_use", "ask_doctor", "ask_doctor_or_pharmacist", "when_using", "stop_use",
                       "pregnancy_or_breast_feeding", "keep_out_of_reach_of_children"]
FDA_EXCERPTS = {"@8.1": r"8\.1\s+Pregnancy", "@8.2": r"8\.2\s+Lactation", "@8.4": r"8\.4\s+Pediatric",
                "@8.5": r"8\.5\s+Geriatric"}           # case-insensitive
FDA_EXCERPT_END = r"\s8\.\d\s+[A-Z]"                    # case-sensitive: the next numbered sub-section
# One leading section heading per line (optionally numbered, e.g. "5 WARNINGS AND PRECAUTIONS"); case-insensitive.
# Group 1 = section number, group 2 = heading words. It is only removed when it really is a heading (see
# FDA_HEAD_NEXT, case-sensitive), when numbered, or when it is "uses"/"purpose(s)" (OTC Drug Facts headings).
FDA_HEAD = (r"^\s*(\d{1,2}(?:\.\d{1,2})*\.?\s+)?(boxed warning|warnings and precautions|warnings and cautions|"
            r"warnings|general precautions|precautions|indications and usage|indications & usage|"
            r"adverse reactions|contraindications|use in specific populations|pregnancy\b(?!\s+category)|lactation|"
            r"nursing mothers|pediatric use|geriatric use|uses|purposes?)\b\s*:?\s*")
FDA_HEAD_NEXT = r"^(?:\s*:|\s*$|\s+[A-Z0-9(])"          # what must follow an un-numbered heading; case-sensitive
# Cross-references such as "( 5.1 )" and "[see Warnings and Precautions (5.2)]"; case-insensitive.
FDA_XREF = (r"\s*(?:\(\s*\d{1,2}(?:\.\d{1,2})*(?:\s*,\s*\d{1,2}(?:\.\d{1,2})*)*\s*\)|\[\s*see [^\]]{0,120}\])")
FDA_CFG = {"sections": FDA_SECTIONS, "otc_sub": FDA_OTC_SUBSECTIONS, "excerpts": FDA_EXCERPTS,
           "end": FDA_EXCERPT_END, "head": FDA_HEAD, "head_next": FDA_HEAD_NEXT, "xref": FDA_XREF, "link_labels": INFO_LINK_LABELS,
           "dailymed": DAILYMED}
# Words of an openFDA label route that fit each dosage form of the data (see _FORM_RULES).
FORM_ROUTE_WORDS = {
    "Tablet/Capsule": ["oral"], "Liquid": ["oral"], "Sachet": ["oral"],
    "Cream/Gel": ["topical", "cutaneous", "vaginal"], "Topical": ["topical", "cutaneous"],
    "Drops": ["ophthalmic", "otic", "auricular", "nasal", "oral"],
    "Injection": ["intravenous", "intramuscular", "subcutaneous"],
    "Inhaler": ["respiratory", "inhalation"], "Nasal spray": ["nasal"], "Patch": ["transdermal"],
    "Suppository": ["rectal", "vaginal"],
}
_FDA_HEAD_RE = re.compile(FDA_HEAD, re.I)
_FDA_HEAD_NEXT_RE = re.compile(FDA_HEAD_NEXT)
_FDA_XREF_RE = re.compile(FDA_XREF, re.I)


def _strip_fda_heading(line):
    """Remove a leading section heading only if it is one (numbered, followed by ':'/end/capital, or Uses/Purpose)."""
    m = _FDA_HEAD_RE.match(line)
    if not m:
        return line
    if m.group(1) or re.match(r"(?:uses|purposes?)$", m.group(2), re.I) or _FDA_HEAD_NEXT_RE.match(line[m.end(2):]):
        return line[m.end():]
    return line


def _now():
    return time.time()


def _utc_date(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d")

# Names that openFDA knows under a different generic name.
NAME_MAP = {
    "paracetamol": "acetaminophen",
    "amoxicillin/clavulanate": "amoxicillin and clavulanate potassium",
}

# Well-known manufacturers whose brands are common in Pakistani pharmacies.
POPULAR_MAKERS = (
    "gsk", "glaxosmithkline", "pfizer", "abbott", "sanofi", "novartis", "getz",
    "searle", "agp", "martin dow", "highnoon", "barrett", "bosch", "atco", "hilton",
    "ccl", "pharmevo", "pharm evo", "platinum", "nabi qasim", "zafa", "genix",
    "ferozsons", "macter", "wilson", "helix", "sami",
)
_POPULAR_RE = re.compile(r"\b(" + "|".join(re.escape(m) for m in POPULAR_MAKERS) + r")")
TOP_MAKERS = 25  # outside Pakistan: the manufacturers with the most listings in this dataset (not popularity)
TABLET = "Tablet/Capsule"


def is_popular(manufacturer):
    return bool(_POPULAR_RE.search(str(manufacturer or "").lower()))


# --------------------------------------------------------------------------- dosage form
_FORM_RULES = [
    ("Inhaler", r"inhaler|\bdpi\b|rotacap|respule|nebul|metered\s*dose|\bpuffs?\b|\bdoses\b|inhalation|aerosol(?!.*(topical|cutaneous))"),
    ("Injection", r"\binj|injection|\bamp|ampoule|ampule|\bvial|infusion|syringe|\bpen\b|kwikpen|cartridge|\biv\b|"
                  r"intravenous|intramuscular|subcutaneous|parenteral"),
    ("Drops", r"\bdrops?\b|eye|ear\b|ophthalmic|opthalmic|\botic\b"),
    ("Nasal spray", r"\bnasal\b"),
    ("Patch", r"\bpatch|transdermal"),
    ("Suppository", r"suppositor|pessar"),
    ("Cream/Gel", r"cream|\bgel\b|ointment|\boint\b|lotion|\bjelly\b|topical|\bspray\b|shampoo|\bfoam\b|\d\s*%"),
    ("Sachet", r"sachet|granules|\bpowder\b"),
    ("Liquid", r"syrup|\bsyp\b|suspension|\bsusp\b|elixir|solution|\boral\s*liq|\bliquid\b|emulsion|"
               r"\bml\b|\d\s*ml"),
    ("Topical", r"\d\s*(gm|g)\b|\bjar\b"),
    ("Tablet/Capsule", r"tablet|\btab|capsule|\bcap|caplet|lozenge|\d\s*'?\s*s\b|\d\s*x\s*\d|\bstrip|"
                       r"^\s*\d+\s*$"),
]
_FORM_RE = [(name, re.compile(rx, re.I)) for name, rx in _FORM_RULES]


def dosage_form(brand, pack):
    """Best-effort dosage form from the product label and pack size (e.g. '2x10's' -> Tablet/Capsule)."""
    pack = "" if pack is None or str(pack).lower() == "nan" else str(pack)
    for text in (f"{brand} {pack}", pack):
        for name, rx in _FORM_RE:
            if rx.search(text):
                return name
    return "Other"


# --------------------------------------------------------------------------- release type / route
# Computed at load time from brand + pack (+ generic) and exported to the Android page by gen_apk.py,
# so the JavaScript never needs these patterns. Two brands are only compared when both are equal.
RELEASE_LABELS = {"ER": "extended/modified release", "DR": "delayed release (enteric-coated)"}
ROUTE_LABELS = {"eye": "eye", "ear": "ear", "eye/ear": "eye/ear", "nasal": "nasal", "vaginal": "vaginal",
                "rectal": "rectal", "mouth": "mouth/sublingual", "skin": "skin (external)"}

# --------------------------------------------------------------------------- labels shown next to results
STATUS_LABELS = {"in_stock": "In stock", "out_of_stock": "Out of stock", "listed": "Availability unknown"}
NO_STATUS_NOTE = "Availability: not reported by this data source."
UNIT_LABELS = {TABLET: "tablet/capsule", "Liquid": "ml"}
POPULAR_LABELS = {
    "PK": ("Well-known makers",
           "Made by a company on this app's short hand-made list of manufacturers widely sold in Pakistan - "
           "not a ranking of sales or quality."),
    "*": ("Major manufacturers (most products in this dataset)",
          "Made by one of the 25 manufacturers with the most products in this dataset - "
          "not a ranking of sales, popularity or quality."),
}
PRICE_CHECK_FACTOR = 10   # a unit price this many times above/below the median of its exact group looks wrong
PRICE_CHECK_MIN = 5       # ... but only groups with at least this many priced rows are checked
NO_SAVING_REASONS = {
    "original_no_price": "No saving shown: your medicine has no price in this data.",
    "original_no_strength": "No saving shown: the strength of your medicine is not listed in this data, so an exact "
                            "match cannot be confirmed. Add the strength to your search (the mg printed on the pack).",
    "original_no_pack_size": "No saving shown: the number of tablets/ml in your medicine's pack could not be read, "
                             "so prices cannot be compared per unit.",
    "original_price_suspect": "No saving shown: your medicine's listed price looks implausible next to the same "
                              "product from other makers.",
    "no_exact_alternative": "No saving shown: no other brand with the same strength, form and release has a "
                            "readable pack size and a plausible price.",
    "already_cheapest": "Your medicine is already the cheapest exact match per unit.",
    "no_prices": "",
}


def popular_label(country):
    """(label, explanation) for the 'popular' view of a country."""
    return POPULAR_LABELS.get(country, POPULAR_LABELS["*"])

_RELEASE_FORMS = {TABLET, "Liquid", "Sachet", "Injection", "Suppository", "Other"}   # forms where words count
_RELEASE_RE = re.compile(
    r"(?P<er>extended|\bextend\b|sustained|controlled[\s-]*release|modified[\s-]*release|prolonged|"
    r"slow[\s-]*release|long[\s-]*acting|\bretard\b|\bchrono\b|\bzok\b|\bocas\b|contin\b|continus|\bdepot\b|"
    r"\bspansules?\b|\bdurules?\b)"
    r"|(?P<dr>delayed|enteric|gastro[\s-]*resistant)"
    r"|(?:^|[^a-z])(?P<ab>sr|er|xr|xl|cr|mr|la|pr|lar|dr|ec)(?![a-z'’.])")   # OD, CD, ODT, MD, DT ... are not markers
_pack_release = {}   # (pack, form) -> set of release classes found in the pack text


def _release_flags(text, form, is_brand):
    found = set()
    for m in _RELEASE_RE.finditer(text):
        if m.group("er"):
            found.add("ER")
        elif m.group("dr"):
            found.add("DR")
        else:
            ab = m.group("ab")
            if form == "Injection" and ab not in ("la", "lar"):
                continue
            if form != TABLET and form != "Injection":
                continue
            if is_brand and m.start("ab") == 0:   # first word of a brand name (Er-Tab, LA-Bis, DR Best)
                continue
            found.add("DR" if ab in ("dr", "ec") else "ER")
    return found


def release_type(brand, pack, form):
    """'' (standard/unmarked), 'ER' (extended/modified release) or 'DR' (delayed release/enteric-coated)."""
    if form not in _RELEASE_FORMS:
        return ""
    pack = "" if pack is None or str(pack).lower() == "nan" else str(pack).lower()
    key = (pack, form)
    if key not in _pack_release:
        _pack_release[key] = _release_flags(pack, form, False)
    found = _pack_release[key] | _release_flags(str(brand).lower().strip(), form, True)
    return "ER" if "ER" in found else "DR" if "DR" in found else ""


_ROUTE_PATTERNS = {
    "eye": r"\beyes?\b|oph?th?almic|\bocular\b",
    "ear": r"\bears?\b|eardrops?|\botic\b|\baural\b|\bauricular\b",
    "nasal": r"\bnasal\b|intranasal|\bnose\s+drops?\b",
    "vaginal": r"vagin|pessar|\bovules?\b",
    "rectal": r"\brectal\b|anorectal|ha?emorrhoid|\benemas?\b",
    "mouth": r"\bmouth|gargle|oromucosal|buccal|sublingual|throat\s+spray|\bdental\b|\boral\s+(?:gel|paste|rinse|spray)\b",
    "skin": r"dusting|\btopical\b|\bskin\b|\bscalp\b|cutaneous",
}
_ROUTE_RE = {k: re.compile(v) for k, v in _ROUTE_PATTERNS.items()}
_MOUTH_TAB = re.compile(r"sublingual|buccal")
# per dosage form: the routes that can apply, first match wins ("eye/ear" = both eye and ear named)
_ROUTE_ORDER = {
    "Drops": ("eye/ear", "eye", "ear", "nasal", "mouth", "rectal"),
    "Cream/Gel": ("eye/ear", "eye", "ear", "nasal", "vaginal", "rectal", "mouth"),
    "Topical": ("eye/ear", "eye", "ear", "nasal", "vaginal", "rectal", "mouth"),
    "Liquid": ("eye/ear", "eye", "ear", "vaginal", "rectal", "mouth", "skin"),
    "Other": ("eye/ear", "eye", "ear", "vaginal", "rectal", "mouth", "skin"),
    TABLET: ("vaginal", "mouth_tab"),
    "Suppository": ("vaginal",),
    "Sachet": ("skin",),
}


def route_of(brand, pack, generic, form):
    """'' (the form's usual route / not stated) or eye, ear, eye/ear, nasal, vaginal, rectal, mouth, skin."""
    order = _ROUTE_ORDER.get(form)
    if not order:
        return ""
    pack = "" if pack is None or str(pack).lower() == "nan" else str(pack)
    text = f"{brand} {pack} {generic}".lower()
    for route in order:
        if route == "eye/ear":
            hit = _ROUTE_RE["eye"].search(text) and _ROUTE_RE["ear"].search(text)
        elif route == "mouth_tab":
            hit, route = _MOUTH_TAB.search(text), "mouth"
        else:
            hit = _ROUTE_RE[route].search(text)
        if hit:
            return route
    return ""


# --------------------------------------------------------------------------- pack size -> units per pack
_Q = r"[\s'\u2019\u2018`\ufffd,]*s?"   # 10's 10s 10’s 10`s 10,s 10 's (and mojibake U+FFFD)
_TAIL = r"(?:\s*(?:blister|tablets?|tabs?|capsules?|caps?))?\s*$"
_AXB = re.compile(r"^(\d{1,3})" + _Q + r"\s*[x*\u00d7]\s*(\d{1,4})" + _Q + _TAIL)
_N = re.compile(r"^(\d{1,4})" + _Q + _TAIL)
_DV1 = re.compile(r"^1 (?:strip|bottle|box|pack|jar) = (\d{1,4}) (?:tablets?|capsules?|softgels?|caplets?)$")
_DVBOX1 = re.compile(r"^1 box = 1 strips? ?; 1 strip = (\d{1,4}) (?:tablets?|capsules?)$")
_IN_TAB = re.compile(r"^(?:strip|bottle|box|pack|packet|jar|tube|blister) of (\d{1,4}) "
                     r"(?:[a-z-]+ ){0,2}(?:tablets?|capsules?|caplets?|softgels?|lozenges?)\b")
_ML = re.compile(r"^(\d{1,4}(?:\.\d+)?)\s*ml(?:\s*bottle)?$")
_IN_ML = re.compile(r"^bottle of (\d{1,4}(?:\.\d+)?) ml\b")
_BD_ML = re.compile(r"^(\d{1,4}(?:\.\d+)?) ml bottle$")
_pack_units = {}   # (pack, form, source, country) -> units or None


def pack_units(pack, form, source, country):
    """Tablets/capsules (or ml, for Liquid) one listed price buys, read from the pack text; None when unknown.

    What a price covers differs by source (checked against the data):
      drap.gov.pk  "N's", "AxB's", "1 TABLET": the whole pack (A*B or N)
      dawaai.pk    "A x B's": ONE strip of B (agrees with dvago for the same product); a single number: unclear -> None
      dvago.pk     "1 strip/bottle = N tablets": N; "1 box = K strips" with K > 1: unclear -> None
      IN (1mg)     "strip/bottle of N tablets": the strip, N (kits / combipacks -> None)
      BD (MedEx)   tablet prices are already per tablet: 1 (kits / combipacks -> None)
      Liquid       one bottle: PK drap/dawaai "Nml", IN "bottle of N ml", BD "N ml bottle"
    Only Tablet/Capsule and Liquid have units. The Android page receives the result (gen_apk.py), not the patterns."""
    key = (pack, form, source, country)
    if key in _pack_units:
        return _pack_units[key]
    p = "" if pack is None or str(pack).lower() == "nan" else str(pack).strip().lower()
    value = None
    if form == TABLET:
        if country == "BD":
            value = None if ("kit" in p or "combipack" in p) else 1
        elif source == "drap.gov.pk":
            m = _AXB.match(p)
            if m:
                value = int(m[1]) * int(m[2])
            else:
                m = _N.match(p)
                value = int(m[1]) if m else None
        elif source == "dawaai.pk":
            m = _AXB.match(p)
            value = int(m[2]) if m else None
        elif source == "dvago.pk":
            m = _DV1.match(p) or _DVBOX1.match(p)
            value = int(m[1]) if m else None
        elif country == "IN" and " ml" not in p and "kit" not in p and "combipack" not in p:
            m = _IN_TAB.match(p)
            value = int(m[1]) if m else None
    elif form == "Liquid":
        m = None
        if country == "PK" and source in ("drap.gov.pk", "dawaai.pk"):
            m = _ML.match(p)
        elif country == "IN":
            m = _IN_ML.match(p)
        elif country == "BD":
            m = _BD_ML.match(p)
        if m:
            value = float(m[1])
            value = int(value) if value == int(value) else value
    value = value if value and value > 0 else None
    _pack_units[key] = value
    return value


# --------------------------------------------------------------------------- name matching
_BASE_CUT = re.compile(r"\s*(?:\d|\b(?:tablets?|tabs?|capsules?|caps?|injections?|inj|syrup|suspension|cream|"
                       r"gel|ointment|drops?|infusion|solution|sachets?|powder|inhaler|spray|lotion|vial|"
                       r"ampoules?|kit)\b).*$")


def brand_base(name):
    """'Zingcef S 1000mg/500mg Injection' -> 'zingcef s' (mirrored in gen_apk.py)."""
    low = str(name).lower()
    return _BASE_CUT.sub("", low).strip(" -/.,") or low


def _levenshtein(a, b, limit=None):
    """Edit distance. With a limit, only distances up to it matter: the result is exact when it is <= limit and
    limit + 1 otherwise (only a band of cells around the diagonal is filled, and the search stops early)."""
    if a == b:
        return 0
    if limit is not None:
        n = len(b)
        if abs(len(a) - n) > limit:
            return limit + 1
        over = limit + 1
        prev = [y if y <= limit else over for y in range(n + 1)]
        for x in range(1, len(a) + 1):
            cur = [over] * (n + 1)
            if x <= limit:
                cur[0] = x
            best, ax = cur[0], a[x - 1]
            for y in range(max(1, x - limit), min(n, x + limit) + 1):
                v = min(prev[y] + 1, cur[y - 1] + 1, prev[y - 1] + (ax != b[y - 1]))
                if v > over:
                    v = over
                cur[y] = v
                if v < best:
                    best = v
            if best > limit:
                return over
            prev = cur
        return prev[n]
    prev = list(range(len(b) + 1))
    for x in range(1, len(a) + 1):
        cur = [x]
        for y in range(1, len(b) + 1):
            cur.append(min(prev[y] + 1, cur[y - 1] + 1, prev[y - 1] + (a[x - 1] != b[y - 1])))
        prev = cur
    return prev[len(b)]


_MAX_EDITS = {}


def _max_edits(m, cutoff):
    """The most edits a pair of names with the longer one of m characters can differ by and still reach cutoff."""
    d = _MAX_EDITS.get((m, cutoff))
    if d is None:
        d = 0
        while d + 1 <= m and 1 - (d + 1) / m >= cutoff:
            d += 1
        _MAX_EDITS[(m, cutoff)] = d
    return d


def _prefix_hits(sorted_names, q):
    """The names that start with q, from a sorted list (binary search, then walk the run)."""
    i = bisect.bisect_left(sorted_names, q)
    out = []
    while i < len(sorted_names) and sorted_names[i].startswith(q):
        out.append(sorted_names[i])
        i += 1
    return out


def close_matches(q, names, cutoff, n):
    """Names whose edit-distance similarity to q is >= cutoff, best first.
    Only names with the same first letter and a similar length are compared (fast on 250k names).
    Mirrored exactly by close() in the Android page (gen_apk.py)."""
    scored = []
    for s in names:
        if not s or s[0] != q[:1] or abs(len(s) - len(q)) > 4:
            continue
        m = max(len(q), len(s))
        limit = _max_edits(m, cutoff)
        if abs(len(s) - len(q)) > limit:
            continue
        d = _levenshtein(q, s, limit)
        if d > limit:
            continue
        score = 1 - d / m
        if score >= cutoff:
            scored.append((-score, s))
    scored.sort()
    return [s for _, s in scored[:n]]


# --------------------------------------------------------------------------- drug information
class DrugInfoFetcher:
    """Drug information for a generic: uses and side effects from curated notes (offline, instant) or the US FDA
    label; warnings, precautions, pregnancy and age text from one US FDA drug label (openFDA); About from
    MedlinePlus (US National Library of Medicine), else Wikipedia (medicine pages only, supplementary).
    Online answers and misses are cached on disk (version 3); curated text is never cached.
    The Android page (gen_apk.py) runs the same chain in JavaScript."""
    FDA = "https://api.fda.gov/drug/label.json"
    MEDLINE = "https://connect.medlineplus.gov/service"
    WIKI = "https://en.wikipedia.org/api/rest_v1/page/summary/"
    CACHE_VERSION = INFO_CFG["version"]
    TIME_BUDGET = 15  # seconds for all online lookups of one generic
    FDA_KEYS = tuple(FDA_SECTIONS)

    def __init__(self, online=True, cache_path=None):
        self.online = online
        self.lock = threading.Lock()
        self.cache_path = cache_path or DRUG_CACHE
        self.cache = {}
        try:
            if os.path.exists(self.cache_path):
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self.cache = data
        except (OSError, ValueError):
            self.cache = {}

    # ----- cache (the key is the generic name only - no personal data is ever stored)
    def _valid(self, hit):
        """A usable v3 entry: a miss, or an answer with sections."""
        if not isinstance(hit, dict) or hit.get("v") != self.CACHE_VERSION:
            return False
        t = hit.get("t")
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            return False
        return bool(hit.get("none")) or isinstance(hit.get("sections"), dict)

    @staticmethod
    def _fresh(hit, now):
        """Answers are refreshed after max_age_days; misses and partial answers are retried after miss_retry_days."""
        days = max(0.0, now - hit["t"]) / 86400   # a time in the future counts as just now
        short = hit.get("none") or hit.get("retry")
        return days < (INFO_CFG["miss_retry_days"] if short else INFO_CFG["max_age_days"])

    def _store(self, gkey, entry):
        """Keep the entry (whitelisted keys only), forget old-version entries, keep the newest max_entries,
        and write the file atomically. A read-only location must not break searching."""
        entry = {k: v for k, v in entry.items() if k in CACHE_KEYS}
        with self.lock:
            self.cache[gkey] = entry
            keep = {k: v for k, v in self.cache.items() if self._valid(v)}
            if len(keep) > INFO_CFG["max_entries"]:
                newest = sorted(keep, key=lambda k: keep[k]["t"], reverse=True)[:INFO_CFG["max_entries"]]
                keep = {k: keep[k] for k in newest}
            for k in [k for k in self.cache if k not in keep]:
                del self.cache[k]
            try:
                data = json.dumps(self.cache, indent=1)
                tmp = self.cache_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(data)
                os.replace(tmp, self.cache_path)
            except (OSError, ValueError, TypeError, RuntimeError):
                pass

    # ----- openFDA label text
    @staticmethod
    def _clean_fda_text(text):
        """Label text without its section heading and cross-references like "( 5.1 )"; never drops a line."""
        if not text:
            return None
        cleaned = []
        for line in str(text).replace("\u200b", "").split("\n"):
            line = _strip_fda_heading(line.strip())
            line = re.sub(r"\s+", " ", _FDA_XREF_RE.sub("", line)).strip()
            if line:
                cleaned.append(line)
        result = "\n".join(cleaned)
        if len(result) > INFO_CFG["section_max"]:
            result = result[:INFO_CFG["section_max"]].rsplit(" ", 1)[0] + "..."
        return result or None

    @staticmethod
    def _join(value):
        if isinstance(value, (list, tuple)):
            return " ".join(str(v) for v in value if v is not None)
        return "" if value is None else str(value)

    def _excerpt(self, label, marker):
        """Text of use_in_specific_populations from sub-section "8.N <heading>" to the next sub-section."""
        text = self._join(label.get("use_in_specific_populations"))
        m = re.search(FDA_EXCERPTS[marker], text, re.I)
        if not m:
            return None
        end = re.search(FDA_EXCERPT_END, text[m.end():])
        return text[m.start():m.end() + end.start()] if end else text[m.start():]

    def _strip_otc(self, label, text):
        """OTC `warnings` repeat do_not_use, ask_doctor ... word for word: cut those out (they are shown as
        precautions / pregnancy)."""
        flat, changed = re.sub(r"\s+", " ", text).strip(), False
        for field in FDA_OTC_SUBSECTIONS:
            sub = re.sub(r"\s+", " ", self._join(label.get(field))).strip()
            if sub and sub in flat:
                flat, changed = flat.replace(sub, " ", 1), True
        return re.sub(r"\s+", " ", flat).strip() if changed else text

    def _field_text(self, label, field):
        if field.startswith("@"):
            return self._clean_fda_text(self._excerpt(label, field))
        raw = self._join(label.get(field))
        return self._clean_fda_text(self._strip_otc(label, raw) if field == "warnings" else raw)

    def _fda_sections(self, label):
        out = {}
        for key, parts in FDA_SECTIONS.items():
            texts = []
            for heading, fields in parts:
                text = next((t for t in (self._field_text(label, f) for f in fields) if t), None)
                if text:
                    texts.append(f"{heading}: {text}" if heading else text)
            if texts:
                out[key] = "\n".join(texts)
        return out

    @staticmethod
    def _fda_names(name):
        """The name, and (for single non-mineral ingredients) the name with each salt: US generics are listed
        as "TRAMADOL HYDROCHLORIDE". "zinc" must not find zinc sulfate, a combination must stay a combination."""
        name = name.replace('"', "").replace("\\", "")
        if " and " in name or name.split(" ")[0] in _MINERALS:
            return [name]
        return [name] + [f"{name} {salt}" for salt in sorted(_SALTS)]

    @staticmethod
    def _as_list(value):
        return [str(x) for x in value] if isinstance(value, list) else ([str(value)] if value else [])

    @staticmethod
    def _openfda(label):
        return label.get("openfda") if isinstance(label.get("openfda"), dict) else {}

    def _fda_meta(self, label, name):
        of = self._openfda(label)
        generic = (self._as_list(of.get("generic_name")) or [name])[0][:100]
        route = ", ".join(r.lower() for r in self._as_list(of.get("route"))[:3])
        t = str(label.get("effective_time") or "")
        date = f"{t[:4]}-{t[4:6]}-{t[6:8]}" if re.fullmatch(r"\d{8}", t) else ""
        set_id = str(label.get("set_id") or "")
        link = safe_link(DAILYMED + set_id) if re.fullmatch(r"[0-9a-fA-F-]{36}", set_id) else ""
        return {"name": generic, "route": route, "date": date}, link

    @staticmethod
    def candidates(gkey):
        """Names to look up: 'multivitamins/multiminerals' -> full name, each ingredient, singular forms."""
        parts = [p for p in gkey.split("/") if p]
        names = [" and ".join(parts), NAME_MAP.get(gkey, "")]
        if len(parts) > 1:
            names += [NAME_MAP.get(p, p) for p in parts]
        else:
            names += [NAME_MAP.get(parts[0], "")] if parts else []
        singular = [re.sub(r"(in|al|ic)s\b", r"\1", n) for n in names]
        out = []
        for n in names + singular:
            if n and n not in out:
                out.append(n)
        return out[:6]

    def fetch(self, generic_name):
        """Everything known about a generic as a dict (None only for an empty name): the sections of INFO_SECTIONS
        and INFO_AGE_SECTIONS, `sources` (section -> source key), `links`, `fda` (label name/route/date),
        `fetched` (UTC date of the online lookup), `about` (the name that was looked up) and `status`:
        "ok" (online answer, cached or fresh), "offline" (nothing cached and no internet) or "none" (the
        services answered but know nothing). Curated text (uses, side effects) is added here, never cached."""
        if not generic_name:
            return None
        gkey = normalize_generic(generic_name)
        entry, status = self._lookup(gkey)
        info = {"gkey": gkey, "status": status, "about": None, "fda": None, "fetched": None, "retry": False,
                "sources": {}, "links": {}}
        info.update({key: None for _, key in INFO_SECTIONS})
        info.update({key: None for _, key, _ in INFO_AGE_SECTIONS})
        if entry:
            sections = entry.get("sections") if isinstance(entry.get("sections"), dict) else {}
            sources = entry.get("sources") if isinstance(entry.get("sources"), dict) else {}
            allowed = {key for _, key in INFO_SECTIONS} | {key for _, key, _ in INFO_AGE_SECTIONS}
            for key, text in sections.items():
                if key in allowed and isinstance(text, str) and text:
                    info[key], info["sources"][key] = text, sources.get(key)
            if isinstance(entry.get("links"), dict):
                info["links"] = {k: safe_link(v) for k, v in entry["links"].items() if isinstance(v, str)}
            if isinstance(entry.get("fda"), dict):
                info["fda"] = entry["fda"]
            info.update(about=entry.get("about"), fetched=entry.get("fetched"), retry=bool(entry.get("retry")))
        curated = get_curated(gkey)
        if curated:
            for key in ("uses", "side_effects"):
                if curated.get(key):
                    info[key], info["sources"][key] = curated[key], "curated"
        return info

    def _lookup(self, gkey):
        """(cache entry or None, status). Fresh cache first; else online; a failed refresh keeps the old answer."""
        hit = self.cache.get(gkey)
        hit = hit if self._valid(hit) else None
        now = _now()
        if hit is not None and (self._fresh(hit, now) or not self.online):
            return (None, "none") if hit.get("none") else (hit, "ok")
        if not self.online:
            return None, "offline"
        entry, reached = self._online(gkey)
        if entry:
            self._store(gkey, entry)
            return entry, "ok"
        if hit is not None and not hit.get("none"):
            return hit, "ok"                  # could not refresh: keep the old answer and its date
        if reached:                           # only remember "no data" when the services actually answered
            self._store(gkey, {"v": self.CACHE_VERSION, "t": int(now), "none": True})
            return None, "none"
        return None, ("none" if hit is not None else "offline")

    def _online(self, gkey):
        """(new cache entry or None, whether any service answered)."""
        deadline = time.time() + self.TIME_BUDGET
        reached, fallback = False, None
        sources = (self._fda_rx, self._fda_otc, self._medline, self._wiki)  # best first
        with ThreadPoolExecutor(max_workers=len(sources)) as pool:
            for name in self.candidates(gkey):  # the whole name in every source before falling back to one ingredient
                if time.time() > deadline:
                    break
                answers = list(pool.map(lambda src: self._ask(src, name), sources))  # ask all sources at once
                reached = reached or any(ok for _, ok in answers)
                rx, otc, med, wiki = (a for a, _ in answers)
                merged = self._merge(rx, otc, med, wiki)
                if not merged:
                    continue
                entry = self._new_entry(name, merged, retry=not all(ok for _, ok in answers))
                if rx or otc or med:
                    return entry, reached
                fallback = fallback or entry   # Wikipedia alone: only if no other name finds a label or MedlinePlus
        return fallback, reached

    @staticmethod
    def _ask(src, name):
        try:
            return src(name)
        except Exception:
            return None, False

    def _new_entry(self, name, merged, retry):
        now = _now()
        entry = {"v": self.CACHE_VERSION, "t": int(now), "fetched": _utc_date(now), "about": name, **merged}
        if retry:
            entry["retry"] = True   # a source was unreachable: the answer is used but looked up again after a week
        return entry

    @staticmethod
    def _merge(rx, otc, med, wiki):
        """One label supplies every FDA section (oral form first, prescription before OTC); About comes from
        MedlinePlus, else Wikipedia - Wikipedia never supplies anything else."""
        fda = next((x for x in (rx, otc) if x and x["oral"]), None) or rx or otc
        sections, sources, links, merged = {}, {}, {}, {}
        if fda:
            for key, text in fda["sections"].items():
                sections[key], sources[key] = text, "fda"
            merged["fda"] = fda["fda"]
            if fda["link"]:
                links["fda"] = fda["link"]
        about = med or wiki
        if about:
            sections["about_text"], sources["about_text"] = about["about_text"], about["source"]
            if about.get("link"):
                links[about["source"]] = about["link"]
        if not sections:
            return None
        return dict(merged, sections=sections, sources=sources, links=links)

    MAX_RESPONSE = 8 * 1024 * 1024   # bytes; a larger answer is treated as no answer

    @staticmethod
    def _get_json(url):
        """Returns (json or None, whether the service answered)."""
        req = urllib.request.Request(url, headers={"User-Agent": "MedicineAlternativeFinder/2.0"})
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                body = resp.read(DrugInfoFetcher.MAX_RESPONSE + 1)
                if len(body) > DrugInfoFetcher.MAX_RESPONSE:
                    return None, False
                return json.loads(body.decode("utf-8")), True
        except urllib.error.HTTPError as e:
            return None, e.code == 404
        except Exception:
            return None, False  # offline / timeout

    def _fda_rx(self, name):
        return self._fda(name, "HUMAN PRESCRIPTION DRUG")

    def _fda_otc(self, name):
        return self._fda(name, "HUMAN OTC DRUG")

    _HOMEOPATHIC = re.compile(r"homeopathic|\bHPUS\b", re.I)

    def _fda(self, name, product_type):
        """The best label whose generic name is exactly `name` or `name` + a salt (so "zinc" does not find a
        zinc-oxide cream, and "tramadol" finds "TRAMADOL HYDROCHLORIDE"): oral form first, then the first one
        with text. Returns ({"sections", "fda", "link", "oral"} or None, whether the service answered)."""
        names = " OR ".join(f'"{n.upper()}"' for n in self._fda_names(name))
        query = urllib.parse.quote(f'openfda.generic_name.exact:({names}) AND openfda.product_type:"{product_type}"')
        data, ok = self._get_json(f"{self.FDA}?search={query}&limit=5")
        labels = [r for r in (data or {}).get("results") or []
                  if isinstance(r, dict) and not self._HOMEOPATHIC.search(json.dumps(r))]
        is_oral = lambda r: "ORAL" in [x.upper() for x in self._as_list(self._openfda(r).get("route"))]
        for label in [r for r in labels if is_oral(r)] + [r for r in labels if not is_oral(r)]:
            sections = self._fda_sections(label)
            if sections:
                meta, link = self._fda_meta(label, name)
                return {"sections": sections, "fda": meta, "link": link, "oral": is_oral(label)}, ok
        return None, ok

    def _medline(self, name):
        q = urllib.parse.urlencode({"mainSearchCriteria.v.cs": "2.16.840.1.113883.6.88",
                                    "mainSearchCriteria.v.dn": name, "knowledgeResponseType": "application/json",
                                    "informationRecipient.languageCode.c": "en"})
        data, ok = self._get_json(f"{self.MEDLINE}?{q}")
        for e in ((data or {}).get("feed") or {}).get("entry") or []:
            title = (e.get("title") or {}).get("_value", "")
            link = next((l.get("href") for l in e.get("link") or [] if l.get("href")), "")
            if title.lower() == name.lower() or "/druginfo/" in link:
                text = html_to_text((e.get("summary") or {}).get("_value", ""))
                if text:
                    return {"about_text": text, "link": safe_link(link.split("?")[0]), "source": "medlineplus"}, ok
        return None, ok

    _MEDICAL = re.compile(r"medicat|drug|vitamin|supplement|antibiotic|hormone|vaccine|analgesic|antihistamin|"
                          r"inhibitor|agonist|antagonist|steroid|pharmac|used to treat|treatment of|mineral", re.I)

    def _wiki(self, name):
        data, ok = self._get_json(self.WIKI + urllib.parse.quote(name[:1].upper() + name[1:].replace(" ", "_")))
        if not data or data.get("type") != "standard":
            return None, ok
        text = data.get("extract", "")
        if not text or not self._MEDICAL.search((data.get("description") or "") + " " + text[:400]):
            return None, ok
        link = ((data.get("content_urls") or {}).get("desktop") or {}).get("page", "")
        return {"about_text": text, "link": safe_link(link), "source": "wikipedia"}, ok


def safe_link(url):
    return url if re.match(r"https://[\w.-]+\.(gov|org)/", url or "") else ""


def html_to_text(s):
    """MedlinePlus summaries are HTML: keep paragraphs and list items as lines."""
    s = re.sub(r"(?i)<\s*(br|/p|/li|/h\d)\s*/?>", "\n", s or "")
    s = re.sub(r"(?i)<\s*li[^>]*>", "- ", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in s.split("\n")]
    text = "\n".join(l for l in lines if l)
    return text[:2000].rsplit(" ", 1)[0] + "..." if len(text) > 2000 else text

def source_line(info, key):
    """Where the text of one section came from: "Source: <source> - label for <NAME> (<route>); label dated
    <date>; retrieved <date>". Curated text has no label and no retrieval date."""
    src = (info.get("sources") or {}).get(key)
    if src not in INFO_SOURCES:
        return ""
    line = "Source: " + INFO_SOURCES[src]
    fda = info.get("fda") or {}
    if src == "fda" and fda.get("name"):
        line += f" - label for {fda['name']}" + (f" ({fda['route']})" if fda.get("route") else "")
        if fda.get("date"):
            line += f"; label dated {fda['date']}"
    if src != "curated" and info.get("fetched"):
        line += f"; retrieved {info['fetched']}"
    return line


def info_view(info, generic, original=None):
    """What the drug-information card shows (web page and command line). `original` = the brand searched, if any.
    sections: [(label, text, source line)]; pregnancy: (label, text, source line or reminder label, cited);
    age: [(label, text, source line, group)] (only for a matching profile age); notes; links: [(label, url)]."""
    sections, pregnancy, age, notes, links = [], None, [], [], []
    for label, key in INFO_SECTIONS:
        text = info.get(key)
        if key != "pregnancy":
            if text:
                sections.append((label, text, source_line(info, key)))
        elif text:
            pregnancy = (label, text, source_line(info, key), True)
        else:
            pregnancy = (label, INFO_TEXT["pregnancy_reminder"], INFO_TEXT["pregnancy_reminder_label"], False)
    for label, key, group in INFO_AGE_SECTIONS:
        if info.get(key):
            age.append((label, info[key], source_line(info, key), group))
    srcs = info.get("sources") or {}
    has_label = "fda" in srcs.values()
    if info.get("status") == "offline":
        notes.append(INFO_TEXT["offline"])
    elif not has_label:
        notes.append(INFO_TEXT["no_label"] if sections else INFO_TEXT["none"])
    about = info.get("about")
    if about:
        if "/" in (info.get("gkey") or "") and " and " not in about:
            notes.append(INFO_TEXT["combo"].format(name=about))
        elif about.lower() != str(generic).lower():
            notes.append(INFO_TEXT["shown_for"].format(name=about))
    route = (info.get("fda") or {}).get("route")
    words = FORM_ROUTE_WORDS.get((original or {}).get("form"))
    if has_label and route and words and not any(w in route for w in words):
        notes.append(INFO_TEXT["route_mismatch"].format(route=route, form=original["form"].lower()))
    for key, label in INFO_LINK_LABELS.items():
        url = safe_link((info.get("links") or {}).get(key))
        if url:
            links.append((label, url))
    return {"sections": sections, "pregnancy": pregnancy, "age": age, "notes": notes, "links": links}


# JavaScript's \s (and String.trim), so the Android page splits text exactly as here
_JS_WS = "[\t-\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"
_POINT_RE = re.compile(f"^{_JS_WS}*[-*\u2022]{_JS_WS}*")
_TRIM_RE = re.compile(f"^{_JS_WS}+|{_JS_WS}+$")
_SENTENCE_RE = re.compile(f"(?<=[.!?]){_JS_WS}+(?=[A-Z(])")


def as_points(text):
    """Drug-info text as points (web and Android pages): [(heading or "", [points])]. A line ending in ":"
    (80 characters or less) starts a heading; "- " lines are its points; a plain line after a heading's list
    starts a group without heading (it is not part of that list); a line over 200 characters is split into
    sentences. Words are never dropped or reordered."""
    groups = [["", [], False]]   # heading, points, has "- " points
    for raw in (text or "").split("\n"):
        bullet = bool(_POINT_RE.match(raw))
        line = _TRIM_RE.sub("", _POINT_RE.sub("", raw, count=1))
        if not line:
            continue
        if line.endswith(":") and len(line) <= 80:
            groups.append([line[:-1], [], False])
            continue
        group = groups[-1]
        if not bullet and group[0] and group[2]:
            group = ["", [], False]
            groups.append(group)
        parts = _SENTENCE_RE.split(line) if len(line) > 200 else [line]
        group[1].extend(p for p in parts if _TRIM_RE.sub("", p))
        group[2] = group[2] or bullet
    return [(h, pts) for h, pts, _ in groups if h or pts]



# --------------------------------------------------------------------------- search engine
class MedicineFinder:
    """Search engine for one country's medicines (data/<country>.csv)."""

    def __init__(self, country=DEFAULT_COUNTRY, online=True, drug_info=None):
        country = (country or DEFAULT_COUNTRY).upper()
        path = os.path.join(DATA_DIR, f"{country}.csv")
        if country not in COUNTRIES or not os.path.exists(path):
            raise FileNotFoundError(f"No medicine data for country '{country}' ({path}). Run build_data.py.")
        self.country = country
        self.country_name = COUNTRIES[country]["name"]
        self.currency = COUNTRIES[country]["currency"]
        self.df = pd.read_csv(path, dtype={"brand": str, "generic": str, "gkey": str, "manufacturer": str,
                                           "pack": str, "strength": str, "skey": str, "form": str,
                                           "status": str, "source": str},
                              keep_default_na=False, na_values={"price": [""]})
        self.drug_info = drug_info or DrugInfoFetcher(online=online)
        self._build_index()

    def _build_index(self):
        df = self.df
        prices = df["price"].astype(float).where(df["price"].notna(), None)
        self.has_prices = bool(df["price"].notna().any())
        makers = Counter(m for m in df["manufacturer"] if m)
        top = {m for m, _ in makers.most_common(TOP_MAKERS)}

        self.records = []
        self.brand_index = {}      # brand (lower) -> record
        self.generic_index = {}    # normalized generic -> [records]
        self.generic_display = {}  # normalized generic -> display name
        def blocks(step=20000):   # columns become plain lists a block at a time: much faster than iterating a Series
            for i in range(0, len(df), step):
                part = df.iloc[i:i + step]
                yield from zip(*(part[c].tolist() for c in ("brand", "generic", "gkey", "manufacturer", "pack",
                                                            "strength", "skey", "form")),
                               prices.iloc[i:i + step].tolist(), part["status"].tolist(), part["official"].tolist(),
                               part["source"].tolist())
        cols = blocks()
        ckeys = {}   # generic text -> compatibility key (salts of _KEEP_SALTS kept)
        for brand, generic, gkey, maker, pack, strength, skey, form, price, status, official, source in cols:
            price = float(price) if price is not None and price == price else None
            units = pack_units(pack, form, source, self.country)
            if generic not in ckeys:
                ckeys[generic] = compat_key(generic)
            rec = {
                "brand": brand, "generic": generic, "manufacturer": maker, "pack_size": pack,
                "strength": strength, "skey": skey, "form": form, "price": price, "status": status,
                "available": status == "in_stock", "official": bool(int(official or 0)), "source": source,
                "popular": (is_popular(maker) if self.country == "PK" else maker in top),
                "release": release_type(brand, pack, form), "route": route_of(brand, pack, generic, form),
                "ckey": ckeys[generic],
                "units": units, "unit_price": price / units if price and units else None, "price_flag": False,
            }
            self.records.append(rec)
            key = brand.lower()   # one entry per brand name; prefer its tablet/capsule
            old = self.brand_index.get(key)
            if old is None or (old["form"] != TABLET and rec["form"] == TABLET):
                self.brand_index[key] = rec
            self.generic_index.setdefault(gkey, []).append(rec)
            self.generic_display.setdefault(gkey, generic)

        self.all_names = sorted(self.brand_index)
        self.all_generics = sorted(self.generic_index)
        bases = {}
        for name in self.all_names:  # per base name: its tablet/capsule first, then the shortest full name
            b = brand_base(name)
            rec = self.brand_index[name]   # tablet first, standard release before extended/delayed, then shortest
            rank = (rec["form"] != TABLET, rec["release"] != "", len(name), name)
            if b not in bases or rank < bases[b][0]:
                bases[b] = (rank, name)
        bases = {b: v[1] for b, v in bases.items()}
        self.base_to_name = bases
        self.all_bases = sorted(bases)
        self.manufacturer_count = len(makers)
        self._flag_prices()

    def _flag_prices(self):
        """Mark rows whose unit price is PRICE_CHECK_FACTOR times above/below the median of their exact group
        (same ingredient, strength, form, release, route; at least PRICE_CHECK_MIN priced rows): probably a data error."""
        groups = {}
        for rec in self.records:
            if rec["unit_price"] is not None and rec["skey"]:
                groups.setdefault((rec["ckey"], rec["skey"], rec["form"], rec["release"], rec["route"]),
                                  []).append(rec)
        for group in groups.values():
            if len(group) < PRICE_CHECK_MIN:
                continue
            med = statistics.median(r["unit_price"] for r in group)
            for r in group:
                r["price_flag"] = r["unit_price"] < med / PRICE_CHECK_FACTOR or r["unit_price"] > med * PRICE_CHECK_FACTOR

    # --- matching -----------------------------------------------------------
    def match(self, query):
        """Returns ('brand'|'generic', key) for the best match, or None."""
        q = re.sub(r"\s+", " ", (query or "").strip().lower())
        if not q:
            return None
        qg = normalize_generic(q)
        if qg in self.generic_index:
            return "generic", qg
        if q in self.brand_index:
            pref = self.base_to_name.get(q)  # "augmentin" (a syrup) -> its tablet, when there is one
            if (pref and pref != q and self.brand_index[q]["form"] != TABLET
                    and self.brand_index[pref]["form"] == TABLET):
                return "brand", pref
            return "brand", q
        if q in self.base_to_name:  # "dolo" -> "Dolo 650 Tablet" (not "Dologel" or "Dolo Drops")
            return "brand", self.base_to_name[q]
        if len(q) >= 2:
            for kind, names in (("brand", self.all_names), ("generic", self.all_generics)):
                hits = _prefix_hits(names, q)   # the lists are sorted
                if hits:
                    return kind, min(hits, key=lambda n: (len(n), n))
        if len(q) >= 3:
            word = re.compile(r"\b" + re.escape(q))
            for kind, names in (("brand", self.all_names), ("generic", self.all_generics)):
                hits = [n for n in names if q in n and word.search(n)]
                if hits:
                    return kind, min(hits, key=lambda n: (len(n), n))
            words = q.split()
            if len(words) > 1:  # "novidat 500mg" -> "Novidat Tablets 500Mg": every word, in any position
                pats = [re.compile(r"\b" + re.escape(w)) for w in words]
                cand = self.all_names
                for w in sorted(set(words), key=len, reverse=True):   # cheap substring filters first
                    cand = [n for n in cand if w in n]
                hits = [n for n in cand if all(p.search(n) for p in pats)]
                if hits:
                    return "brand", min(hits, key=lambda n: (len(n), n))
            close = close_matches(q, self.all_bases, 0.8, 1)
            if close:
                return "brand", self.base_to_name[close[0]]
            close = close_matches(qg, self.all_generics, 0.8, 1)
            if close:
                return "generic", close[0]
        return None

    def suggestions(self, query, n=5):
        q = (query or "").strip().lower()
        if not q:
            return []
        return [self.brand_index[self.base_to_name[b]]["brand"]
                for b in close_matches(q, self.all_bases, 0.6, n)]

    def search(self, query, fetch_info=True):
        m = self.match(query)
        if not m:
            return None
        kind, key = m
        if kind == "brand":
            original = self.brand_index[key]
            # a strength was asked for only if the exact product was named or a number was typed
            q = re.sub(r"\s+", " ", query.strip().lower())
            exact = key == q or bool(re.search(r"\d", q))
            res = self.alternatives(normalize_generic(original["generic"]), original, fetch_info, exact)
            if res is not None:
                res["release_notice"] = self._release_notice(q, key, original)
            return res
        salt = compat_key(query)   # "metoprolol succinate" -> only that salt (when it differs from the plain key)
        return self.alternatives(key, None, fetch_info, salt=salt if salt != key else None)

    def _release_notice(self, q, key, original):
        """A bare brand name that could only be matched to an extended/delayed-release product: name up to 3
        standard-release tablets of the same brand family (same ingredient, route), else None."""
        if key == q or not original["release"] or original["form"] != TABLET:
            return None
        prefix = q + " "
        found = []
        for i in range(bisect.bisect_left(self.all_names, prefix), len(self.all_names)):
            name = self.all_names[i]
            if not name.startswith(prefix):
                break
            r = self.brand_index[name]
            if r["form"] == TABLET and r["release"] == "" and r["ckey"] == original["ckey"] \
                    and r["route"] == original["route"]:
                found.append(name)
        if not found:
            return None
        found.sort(key=lambda n: (len(n), n))
        return {"matched": original["brand"], "standard": [self.brand_index[n]["brand"] for n in found[:3]]}

    def _pick(self, rows, original, unit_sort):
        """Rows to show from one tier, best first. Out-of-stock alternatives are hidden when others exist;
        the searched medicine itself is always kept. Returns (rows, number of out-of-stock rows hidden)."""
        alts = [b for b in rows if b is not original]
        on_sale = [b for b in alts if b["status"] != "out_of_stock"]
        if self.has_prices:
            pick = ([b for b in on_sale if b["price"]] or [b for b in alts if b["price"]] or on_sale or alts)
        else:
            pick = on_sale or alts
        picked = {id(b) for b in pick}
        hidden = sum(1 for b in alts if id(b) not in picked and b["status"] == "out_of_stock")
        if original is not None and any(b is original for b in rows):
            pick = pick + [original]
        if not self.has_prices:
            key = lambda b: (not b["popular"], b["brand"].lower())
        elif unit_sort:   # per tablet/ml; unreadable pack sizes after, by pack price
            key = lambda b: (b["unit_price"] is None,
                             b["unit_price"] if b["unit_price"] is not None else (b["price"] or math.inf),
                             b["brand"].lower())
        else:
            key = lambda b: (b["price"] or math.inf, b["brand"].lower())
        return sorted(pick, key=key), hidden

    def alternatives(self, generic_key, original=None, fetch_info=True, same_strength=True, salt=None):
        """All brands with the same active ingredient(s), cheapest first.

        A searched brand is compared like for like: same dosage form (tablets with tablets ...), release
        type (standard / extended / delayed), route (eye, ear ...) and kept salt (_KEEP_SALTS). The list has two tiers:
        `exact` = the same strength too (needs a strength on the searched brand), `comparable` = same
        ingredients, form, release and route but another or unlisted strength (check with a pharmacist).
        With same_strength (a strength was typed) and at least one exact alternative, comparable is hidden
        (comparable_hidden counts them). Rows are ranked by unit price (per tablet/capsule, per ml for
        liquids) where the pack size could be read, after them by pack price. A saving is only worked out per
        unit between exact matches, and only when the searched medicine has a strength, a price and a readable
        pack size; otherwise no_saving_reason says why (keys of NO_SAVING_REASONS). Rows flagged price_flag
        (unit price 10x away from their exact group's median) stay listed but are never the cheapest.
        A generic search lists everything in one list (exact/comparable are None); for it `salt` (a compat_key)
        narrows the list when rows match it. Records are shared: nothing per search is written onto them.
        """
        brands = self.generic_index.get(generic_key)
        if not brands:
            return None

        form = original["form"] if original and original["form"] != "Other" else None
        pool = [b for b in brands if b["form"] == form] if form else list(brands)
        if not pool:
            pool, form = list(brands), None
        if original:   # like for like: never mix release types, routes or kept salts
            pool = [b for b in pool if b["release"] == original["release"] and b["route"] == original["route"]
                    and b["ckey"] == original["ckey"]] or [original]
            salt = original["ckey"] if original["ckey"] != generic_key else None
        elif salt:
            narrowed = [b for b in pool if b["ckey"] == salt]
            if narrowed:
                pool = narrowed
            else:
                salt = None

        strength = exact = comparable = None
        comparable_hidden = 0
        strength_fallback = False
        saving = saving_pct = saving_per_unit = None
        reason = None
        cheapest = None
        basis = None
        saving_units = None
        if original:
            sk = original["skey"]
            exact_all = [b for b in pool if b is original or (sk and b["skey"] == sk)]
            exact_ids = {id(b) for b in exact_all}
            comp_all = [b for b in pool if id(b) not in exact_ids]
            strength_only = bool(same_strength and sk and len(exact_all) >= 2)
            if strength_only:   # a strength was typed: other strengths are hidden, only counted
                comparable_hidden, comp_all = len(comp_all), []
                strength = original["strength"]
            strength_fallback = bool(same_strength and sk and len(exact_all) < 2)
            unit_sort = form is not None
            exact, hidden_exact = self._pick(exact_all, original, unit_sort)
            comparable, hidden_comp = self._pick(comp_all, None, unit_sort)
            shown = exact + comparable
            oos_hidden = hidden_exact + hidden_comp
            alts = [b for b in pool if b is not original]
        else:
            shown, oos_hidden = self._pick(pool, None, False)
            alts = pool
        all_out_of_stock = bool(alts) and all(b["status"] == "out_of_stock" for b in alts)

        priced = [b["price"] for b in shown if b["price"]]
        has_prices = self.has_prices and bool(priced)
        original_price = original["price"] if original and original["price"] else None
        if original:
            if not self.has_prices:
                reason = "no_prices"
            elif not original["price"]:
                reason = "original_no_price"
            elif not original["skey"]:
                reason = "original_no_strength"
            elif original["unit_price"] is None:
                reason = "original_no_pack_size"
            elif original["price_flag"]:
                reason = "original_price_suspect"
            else:
                candidates = [b for b in exact if b["unit_price"] is not None and not b["price_flag"]]
                if not [b for b in candidates if b is not original]:
                    reason = "no_exact_alternative"
                else:
                    cheapest = min(candidates, key=lambda b: (b["unit_price"], b["brand"].lower()))
                    if cheapest is original or cheapest["unit_price"] >= original["unit_price"]:
                        reason = "already_cheapest"
                    else:
                        saving_per_unit = original["unit_price"] - cheapest["unit_price"]
                        saving_units = original["units"]
                        saving = saving_per_unit * saving_units
                        saving_pct = saving_per_unit / original["unit_price"] * 100
                        basis = original["strength"]
        else:
            candidates = [b for b in shown if b["price"] and not b["price_flag"]]
            cheapest = candidates[0] if candidates else None
        label, note = popular_label(self.country)

        return {
            "generic": self.generic_display.get(generic_key, brands[0]["generic"]),
            "country": self.country,
            "currency": self.currency,
            "price_per": COUNTRIES[self.country].get("per", "pack"),
            "has_prices": has_prices,
            "brands": shown,
            "original": original,
            "original_price": original_price,
            "form": form,
            "release": original["release"] if original else None,
            "route": original["route"] if original else None,
            "salt": salt,
            "strength": strength,
            "only_in_stores": oos_hidden > 0,
            "total_brands": len(brands),
            "compared": len(pool),
            "in_stores": sum(1 for b in pool if b["status"] != "out_of_stock"),
            "price_min": min(priced) if priced else None,
            "price_max": max(priced) if priced else None,
            "cheapest": cheapest,
            "saving_basis": basis,
            "saving": saving,
            "saving_pct": saving_pct,
            "saving_per_unit": saving_per_unit,
            "saving_unit": UNIT_LABELS.get(original["form"]) if original else None,
            "saving_units": saving_units,
            "no_saving_reason": reason if original else None,
            "exact": exact,
            "comparable": comparable,
            "comparable_hidden": comparable_hidden,
            "strength_fallback": strength_fallback,
            "oos_hidden": oos_hidden,
            "all_out_of_stock": all_out_of_stock,
            "all_listed": bool(shown) and all(b["status"] == "listed" for b in shown),
            "popular_label": label,
            "popular_note": note,
            "release_notice": None,
            "drug_info": self.drug_info.fetch(generic_key) if fetch_info else None,
        }


class FinderPool:
    """One MedicineFinder per country, loaded on first use (thread-safe)."""

    def __init__(self, online=True):
        self.drug_info = DrugInfoFetcher(online=online)
        self.online = online
        self.finders = {}
        self.lock = threading.Lock()

    def get(self, country):
        country = (country or DEFAULT_COUNTRY).upper()
        if country not in available_countries():
            country = DEFAULT_COUNTRY
        finder = self.finders.get(country)
        if finder is not None:   # already loaded: no lock, so it never waits for another country that is loading
            return finder
        with self.lock:
            if country not in self.finders:
                self.finders[country] = MedicineFinder(country, self.online, self.drug_info)
            return self.finders[country]


# --------------------------------------------------------------------------- CLI
def money(res_or_cur, value):
    cur = res_or_cur["currency"] if isinstance(res_or_cur, dict) else res_or_cur
    return f"{cur} {value:,.2f}" if value else "price n/a"


_SHORT_STATUS = {"in_stock": "In stock", "out_of_stock": "Out", "listed": "Unknown"}


def _display_brand_list(brands, original, header, currency, show_unit=False):
    print(f"\n  {BL(header)}")
    print(f"  {'#':<4} {'Brand':<32} {'Manufacturer':<24} {'Strength':<14} {'Form':<15} {'Price':<14} "
          f"{'Unit price':<12} Avail.")
    print(f"  {D('-' * 128)}")
    for i, b in enumerate(brands):
        mark = f" {Y('<< your medicine')}" if original is not None and b is original else ""
        if b.get("official"):
            mark = f" {D('(official price)')}" + mark
        if b.get("price_flag"):
            mark += f" {R('(price may be wrong)')}"
        name = b["brand"][:32]
        name = B(f"{name:<32}") if i == 0 else f"{name:<32}"
        maker = D("{:<24}".format(b["manufacturer"][:24]))
        unit = ("" if not b["price"] or not show_unit
                else f"{b['unit_price']:.2f}" if b["unit_price"] is not None else "pack n/r")
        avail = _SHORT_STATUS.get(b["status"], "")
        price = G("{:<14}".format(money(currency, b["price"])))
        print(f"  {i + 1:<4} {name} {maker} {b['strength'][:14]:<14} {b['form']:<15} "
              f"{price} {unit:<12} {avail}{mark}")


def print_results(res, limit=10):
    sep, sub = BL("=" * 72), BL("-" * 72)
    brands = res["brands"]
    print(f"\n{sep}")
    print(f"  {B('Generic:')} {res['generic']}   {D('(' + COUNTRIES[res['country']]['name'] + ')')}")
    if res["original"]:
        o = res["original"]
        details = ", ".join(x for x in (o["strength"], o["pack_size"], o["form"]) if x)
        print(f"  {B('You searched:')} {o['brand']} ({details}) - {money(res, res['original_price'])}")
    line = f"  {B('Alternatives:')} {len(brands)} brands"
    filters = [x for x in (res["strength"], res["form"], RELEASE_LABELS.get(res["release"]),
                           ROUTE_LABELS.get(res["route"]), res["salt"]) if x]
    if filters:
        line += f" ({' '.join(filters)} only)"
    if res["oos_hidden"]:
        line += f" on sale ({res['oos_hidden']} out-of-stock hidden) - {res['total_brands']} brands in total"
    elif res["all_out_of_stock"]:
        line += " - all alternatives are marked out of stock (shown)"
    print(line)
    if res["comparable_hidden"]:
        print(f"  {D(str(res['comparable_hidden']) + ' other strengths hidden - search the name without the strength to see them')}")
    notice = res.get("release_notice")
    if notice:
        print(f"  {Y('Note:')} '{notice['matched']}' is an extended/delayed-release product. "
              f"Standard-release versions: {', '.join(notice['standard'])}")
    print(sep)

    show_unit = res["has_prices"]
    if res["exact"] is not None:
        title = f"Exact match - top {min(limit, len(res['exact']))}:" if res["has_prices"] \
            else f"Exact match - first {min(limit, len(res['exact']))}:"
        _display_brand_list(res["exact"][:limit], res["original"], title, res["currency"], show_unit)
        if res["comparable"]:
            _display_brand_list(res["comparable"][:limit], None,
                                "Comparable - check with a pharmacist (other or unlisted strength):",
                                res["currency"], show_unit)
    else:
        title = f"Top {min(limit, len(brands))} Cheapest:" if res["has_prices"] else f"First {min(limit, len(brands))}:"
        _display_brand_list(brands[:limit], res["original"], title, res["currency"], show_unit)
    print(sub)
    if res["has_prices"]:
        print(f"  {B('Price range:')} {G(money(res, res['price_min']))} {D('(lowest)')}  to  "
              f"{G(money(res, res['price_max']))} {D('(highest)')}")
        print(f"  {D('Prices are per ' + res['price_per'] + '. Unit price = pack price / tablets or ml read from the '
                    'pack size; pack n/r = pack size not read, listed last.')}")
        if res["all_listed"]:
            print(f"  {D(NO_STATUS_NOTE)}")
    else:
        print(f"  {D('Prices are not available for ' + COUNTRIES[res['country']]['name'] + ' in this dataset.')}")

    if res["saving"]:
        print(sub)
        unit = res["saving_unit"] or "unit"
        msg = ">>> POSSIBLE SAVING: {} per {} ({:.1f}% less)".format(money(res, res["saving_per_unit"]), unit,
                                                                    res["saving_pct"])
        if res["saving_units"] and res["saving_units"] > 1:
            msg += " = {} for {} (your pack)".format(money(res, res["saving"]), f"{res['saving_units']:g} {unit}s")
        print(f"  {Y(msg)}")
        same = "same generic: " + res["generic"] + (", " + res["saving_basis"] if res["saving_basis"] else "")
        print(f"      {B('Cheapest exact match:')} '{res['cheapest']['brand']}' {D('(' + same + ')')}")
    elif res["no_saving_reason"] and NO_SAVING_REASONS.get(res["no_saving_reason"]):
        print(sub)
        print(f"  {D(NO_SAVING_REASONS[res['no_saving_reason']])}")

    info = res["drug_info"]
    if info:
        view = info_view(info, res["generic"], res["original"])
        print(f"\n{sep}\n  {B('DRUG INFORMATION')}\n{sep}")
        shown = view["sections"] + ([view["pregnancy"]] if view["pregnancy"] else [])
        for label, text, src, *_ in shown:
            print(f"\n  {BL(label.upper() + ':')}")
            for line in text.split("\n"):
                if line.strip():
                    print(f"    {line.rstrip()}")
            print(f"    {D(src)}")
        for note in view["notes"]:
            print(f"\n  {D(note)}")
        for label, url in view["links"]:
            print(f"  {D(label + ': ' + url)}")
    print(f"\n  {Y(SAFETY_NOTE)}\n")


def banner():
    os.system("cls" if os.name == "nt" else "clear")
    print()
    print(f"  {BL('=' * 72)}")
    print(f"       {B('MEDICINE ALTERNATIVE FINDER')}  -  {M('WORLDWIDE')}")
    print(f"       {D('Find cheaper alternatives for your prescribed medicines')}")
    print(f"  {BL('=' * 72)}")
    print()


def show_help():
    print(f"  {BL('Commands:')}")
    print(f"    {G('<medicine name>')}   - Search by brand or generic name")
    print(f"    {Y('country <code>')}    - Switch country: " +
          ", ".join(f"{cc} ({COUNTRIES[cc]['name']})" for cc in available_countries()))
    print(f"    {Y('list')}              - Show dataset statistics")
    print(f"    {Y('clear')}             - Clear the screen")
    print(f"    {Y('help')}              - Show this help")
    print(f"    {R('q')}                 - Quit")
    print()
    print(f"  {D('Examples:')} panadol, augmentin, paracetamol, ibuprofen, dolo, tylenol")
    print()


def list_all_medicines(mf):
    print(f"\n  {BL('=' * 72)}\n  {B('DATASET OVERVIEW - ' + mf.country_name.upper())}\n  {BL('=' * 72)}")
    print(f"  {B('Medicines:')} {len(mf.records):,}")
    print(f"  {B('Generics:')} {len(mf.all_generics):,}")
    print(f"  {B('Manufacturers:')} {mf.manufacturer_count:,}")
    print(f"  {B('With price:')} {sum(1 for r in mf.records if r['price']):,}")
    print(f"\n  {D('Example brands:')} {', '.join(r['brand'] for r in mf.records[:8])}...\n")


def main():
    pool = FinderPool()
    try:
        mf = pool.get(DEFAULT_COUNTRY)
    except FileNotFoundError as e:
        print(f"  {e}")
        sys.exit(1)
    banner()
    dm = f" {M('[Dark Mode]')}" if DARK_MODE else ""
    print(f"  {B('Country:')} {mf.country_name} | {len(mf.records):,} medicines | "
          f"{mf.manufacturer_count:,} manufacturers{dm}")
    print(f"  Other countries: {', '.join(c for c in available_countries() if c != mf.country)} "
          f"(type {Y('country IN')})")
    print(f"  Type {Y('help')} for commands\n")

    pending = None   # text typed at the [a]ll / [p] prompt that is really the next search
    while True:
        if pending is not None:
            query, pending = pending, None
        else:
            try:
                query = input(f"  [{mf.country}] Enter medicine name > ").strip()
            except (KeyboardInterrupt, EOFError):
                print("\n  Goodbye! Stay healthy.")
                break
        cmd = query.lower()
        if cmd in ("q", "quit", "exit"):
            print("  Goodbye! Stay healthy.")
            break
        if not query:
            continue
        if cmd == "help":
            show_help()
            continue
        if cmd == "list":
            list_all_medicines(mf)
            continue
        if cmd in ("clear", "cls"):
            banner()
            continue
        if cmd.startswith("country"):
            code = cmd.split()[-1].upper() if len(cmd.split()) > 1 else ""
            if code in available_countries():
                print(f"  Loading {COUNTRIES[code]['name']}...")
                mf = pool.get(code)
                print(f"  {G('Country:')} {mf.country_name} - {len(mf.records):,} medicines\n")
            else:
                print(f"  Available: {', '.join(available_countries())}  (e.g. country IN)\n")
            continue

        res = mf.search(query)
        if res is None:
            print(f"  No medicine found matching '{query}' in {mf.country_name}")
            tips = mf.suggestions(query)
            if tips:
                print(f"  Did you mean: {', '.join(tips)}?")
            else:
                print("  Tip: type 'help' for examples, or search by generic name")
            continue

        print_results(res)
        brands = res["brands"]
        popular = [b for b in brands if b["popular"]][:5]
        options = (["[a]ll"] if len(brands) > 10 else []) + ([f"[p] {res['popular_label']} (5)"] if popular else [])
        if not options:
            continue
        try:
            opt = input(f"  {' / '.join(options + ['[Enter] search again'])} > ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print("\n  Goodbye! Stay healthy.")
            break
        if opt == "a" and len(brands) > 10:
            _display_brand_list(brands, res["original"], f"All {len(brands)} Alternatives:", res["currency"],
                                res["has_prices"])
        elif opt == "p" and popular:
            print(f"  {D(res['popular_note'])}")
            _display_brand_list(popular, res["original"], res["popular_label"] + ":", res["currency"],
                                res["has_prices"])
        elif opt not in ("", "a", "p"):
            pending = opt   # a new search or command (e.g. "country US")
        print()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "web":
        from app import app
        print("  Starting web interface...")
        print("  Open http://127.0.0.1:5000 in your browser")
        print("  Press Ctrl+C to stop")
        app.run(host="127.0.0.1", port=5000, debug=False)
    else:
        main()
