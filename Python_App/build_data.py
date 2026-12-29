"""Builds the medicine data for every country into Python_App/data/<CC>.csv.

Sources (all public):
  PK  dawaai.pk + dvago.pk retail data (original project data) and the official
      DRAP PharmaPrice Index - https://e.dra.gov.pk/public/price (crawled politely, resumable)
  IN  Indian Medicine Dataset (1mg.com, 253k medicines, MIT) - github.com/junioralive/Indian-Medicine-Dataset
  BD  Medicine Dataset of Bangladesh (medex.com.bd, MIT) - huggingface.co/datasets/ArnobBot/Medicine-Dataset-of-Bangladesh
  US  FDA National Drug Code Directory (public domain) - open.fda.gov/data/ndc
  CA  Health Canada Drug Product Database (Open Government Licence - Canada)

    python build_data.py              # all countries
    python build_data.py PK IN        # only some
Downloads are cached in the system temp folder; run gen_apk.py afterwards for the Android app.
"""
import argparse
import html
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from collections import Counter, defaultdict

import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from drug_knowledge import normalize_generic  # noqa: E402
from main import dosage_form  # noqa: E402

_VOCAB_KEYS = {}


def vocab_keys(vocab):
    if id(vocab) not in _VOCAB_KEYS:
        _VOCAB_KEYS.clear()
        _VOCAB_KEYS[id(vocab)] = sorted(vocab)
    return _VOCAB_KEYS[id(vocab)]


_FUZZY = {}


def _osa(a, b):
    """Edit distance where swapping two neighbouring letters counts as one typo."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = a[i - 1] != b[j - 1]
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[len(a)][len(b)]


def _fuzzy(key, vocab):
    """Correct a DRAP spelling slip to a known ingredient (at most ~1 typo per 9 letters)."""
    if key not in _FUZZY:
        best = None
        for k in vocab_keys(vocab):
            if abs(len(k) - len(key)) > 2:
                continue
            score = 1 - _osa(key, k) / max(len(k), len(key))
            if score >= 0.88 and (best is None or score > best[0]):
                best = (score, k)
        _FUZZY[key] = [best[1]] if best else []
    return _FUZZY[key]


_BIOLOGIC = re.compile(r"vaccin|virus|virion|strain|antigen|serum|sera\b|toxoid|haemagglutinin", re.I)

SOURCE = "drap.gov.pk"
SOURCE_URL = "https://e.dra.gov.pk/public/price"
PAGE_URL = SOURCE_URL + "?page={}"
HEADERS = {"User-Agent": "MedicineFinder-dataset-builder/1.0 (polite crawler)"}

# --------------------------------------------------------------------------- download
_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_DIV = re.compile(r"<div[^>]*>([^<]*)</div>")
_TAG = re.compile(r"<[^>]+>")


def _text(s):
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", s))).strip()


def parse_page(page_html):
    body = page_html.split("<tbody", 1)[-1].split("</tbody>", 1)[0]
    rows = []
    for tr in _ROW.findall(body):
        tds = _TD.findall(tr)
        if len(tds) < 7:
            continue
        names = [html.unescape(d).strip() for d in _DIV.findall(tds[0]) if d.strip()]
        makers = [html.unescape(d).strip() for d in _DIV.findall(tds[2]) if d.strip()]
        try:
            price = float(_text(tds[5]).replace("Rs", "").replace(",", ""))
        except ValueError:
            price = None
        rows.append({
            "product": names[0] if names else _text(tds[0]),
            "composition": names[1] if len(names) > 1 else "",
            "reg_no": _text(tds[1]),
            "manufacturer": makers[0] if makers else _text(tds[2]),
            "category": _text(tds[3]),
            "pack_size": _text(tds[4]),
            "price": price,
            "effective": _text(tds[6]),
        })
    return rows


def _get(page, tries=5):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(PAGE_URL.format(page), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:
            print(f"  page {page}: {e} (retrying)", flush=True)
            time.sleep(5 * (attempt + 1))
    return None


def download(cache):
    """Fetch every page once (one request at a time); resumes from `cache`."""
    done = set()
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            done = {json.loads(line)["page"] for line in f if line.strip()}
    first = _get(1)
    if first is None:
        raise SystemExit("Cannot reach e.dra.gov.pk - check the internet connection.")
    m = re.search(r"Showing page\s*<span[^>]*>\s*\d+\s*</span>\s*of\s*<span[^>]*>\s*(\d+)", first)
    pages = int(m.group(1)) if m else 1
    print(f"DRAP price index: {pages} pages, {len(done)} already downloaded", flush=True)
    failed = []
    with open(cache, "a", encoding="utf-8") as f:
        for p in range(1, pages + 1):
            if p in done:
                continue
            page_html = first if p == 1 else _get(p)
            if page_html is None:
                failed.append(p)
                continue
            f.write(json.dumps({"page": p, "rows": parse_page(page_html)}, ensure_ascii=False) + "\n")
            f.flush()
            if p % 100 == 0:
                print(f"  {p}/{pages} pages", flush=True)
            time.sleep(0.4)
    if failed:
        print(f"  {len(failed)} pages failed - run again to retry them: {failed[:20]}", flush=True)


def load_cache(cache):
    rows = []
    with open(cache, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.extend(json.loads(line)["rows"])
    return rows


# --------------------------------------------------------------------------- composition -> generic
_UNIT = r"(?:mg|mcg|µg|ug|g|gm|gms|grams?|kg|iu|i\.u\.|units?|u|ml|l|%|w/w|w/v|v/v|million|billion|miu|mmol|meq|micrograms?|milligrams?|lac|lakh|cfu|vp|ha)"
_STRENGTH = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:x\s*10\s*\d*\s*)?" + _UNIT + r"(?![a-z])", re.I)
_NOISE = [
    (r"[^\x20-\x7e]", " "),                                   # garbled characters
    (r"\.{2,}|_{2,}|-{2,}", " "),                             # dotted leaders
    (r"\bea?t?ch\b[^:]{0,80}?\bcontain(?:s|ing)?\s*[:;.]*-?", " "),  # "Each vial contains:"
    (r"\bcontain(?:s|ing)?\s*[:;]", " "),
    (r"\b\d*\s*(?:ml|g|gm)?\s*(?:of\s+)?(?:solution|suspension|syrup|cream|ointment|gel)\s+contains?\s*:?", " "),
    (r"\((?:as|eq|equivalent|equiv)\b[^)]*\)", " "),          # "(as HCl)"
    (r"\((?:usp|bp|ph\.?\s*eur|in-?house|blended|with|manufacturer|innovator)[^)]*\)?", " "),
    (r"\b(?:manufacturer|innovator)\W*s?\W*(?:specifications?|specs?)?", " "),
    (r"\bint\.?\s*ph\.?", " "),
    (r"\b[wv]\s*/\s*[wv]\b", " "),
    (r"\b(?:u\.?s\.?p|b\.?p|ph\.?\s*eur|eup|jp|in-?house)\b\.?\s*(?:specifications?|specs?)?\.?", " "),
    (r"\bspecifications?\b", " "),
]
_EQ_TO = re.compile(r"[a-z][a-z\s\-]*?\b(?:e\.?q\.?|equivalent|equiv\.?)\s*to\b", re.I)
_EQ_AFTER = re.compile(r"^\s*(?:e\.?q\.?|equivalent|equiv\.?)\s*to\b|corresponds?|approx|activity", re.I)
_AS_SALT = re.compile(r"\bas\s+[a-z]+(?:\s+(?:hydrochloride|hcl|sodium|potassium|sulphate|sulfate|"
                      r"trihydrate|monohydrate|maleate|citrate|phosphate))?\b", re.I)
_JUNK_WORDS = re.compile(r"\b(?:and|with|per|tablet|tablets|capsule|capsules|injection|vial|ampoule|dose|"
                         r"film|coated|contains?|each|of|the|for|ip|dried|powder|sterile|"
                         r"micronized|base|free|tabs?|caps?|extended|sustained|delayed|modified|release|"
                         r"sachets?|vials?|origin|rdna|dispersion|hpmc|specs?|specifications?)\b", re.I)


def split_composition(comp):
    """'Each vial contains: Piperacillin as Sodium 2gm/ Tazobactam as Sodium 250mg'
       -> ['Piperacillin', 'Tazobactam']"""
    t = comp or ""
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", t)            # "LevetiracetamEach" -> "Levetiracetam Each"
    t = re.sub(r"([A-Z]{2,})([A-Z][a-z])", r"\1 \2", t)   # "TABLETLevonorgestrel"
    for rx, rep in _NOISE:
        t = re.sub(rx, rep, t, flags=re.I)
    t = _EQ_TO.sub(" ", t)
    t = _AS_SALT.sub(" ", t)
    t = re.sub(r"\(\s*\)", " ", t)
    chunks = _STRENGTH.split(t) if _STRENGTH.search(t) else [t]
    names = []
    for c in chunks:
        if _EQ_AFTER.search(c):
            continue  # "... eq. to 34mg Colistin base activity" restates the same ingredient
        c = _JUNK_WORDS.sub(" ", c)
        c = re.sub(r"[^A-Za-z\s\-']", " ", c)
        c = re.sub(r"\b[a-zA-Z]\b", " ", c)  # stray single letters
        c = re.sub(r"\b(\w+)(\s+\1\b)+", r"\1", c, flags=re.I)  # "Streptomycin Streptomycin"
        c = re.sub(r"\s+", " ", c).strip(" -'")
        if 3 <= len(c) <= 45 and re.search(r"[aeiou]", c, re.I):
            names.append(c)
    return names


def build_vocab(existing_generics):
    """Known ingredient keys (from the current dataset) -> display name."""
    vocab = {}
    for g in existing_generics:
        for part in re.split(r"\s*[/+]\s*", str(g)):
            key = normalize_generic(part)
            if key and "/" not in key and len(key) >= 4:
                vocab.setdefault(key, part.strip().title() if part.islower() else part.strip())
    return vocab


_NOT_INGREDIENT = re.compile(r"\b(?:pharma\w*|ltd|pvt|laborator\w*|oral|infusion|im|iv|inj|syp|syrup|"
                             r"suspension|solution|drops?|cream|gel|ointment|lotion|spray|inhaler|sachets?|"
                             r"vaccine|strain|purified|lyophili[sz]ed|recombinant|human|agent)\b", re.I)


def to_generic(comp, vocab, vocab_re, product="", known_only=False):
    names = split_composition(comp)
    if not names:
        return None
    brand_words = set(re.findall(r"[a-z]{3,}", product.lower()))
    known, unknown, brandlike = [], [], []
    for n in names:
        key = normalize_generic(n)
        if key in vocab:
            known.append(vocab[key])
            continue
        hits = vocab_re.findall(key)   # longest known ingredient inside the chunk
        if hits:
            known.extend(vocab[h] for h in hits)
        elif not known_only and len(n.split()) <= 4 and not _NOT_INGREDIENT.search(n):
            fixed = _fuzzy(key, vocab) if len(key) >= 6 else []
            if fixed:  # DRAP spelling slip, e.g. "Ceftrixone" -> Ceftriaxone
                known.append(vocab[fixed[0]])
                continue
            name = n.title() if n.isupper() or n.islower() else n
            # a chunk sharing words with the product name may be the brand itself
            (brandlike if set(re.findall(r"[a-z]{3,}", n.lower())) & brand_words else unknown).append(name)
    out = known + unknown
    if not out:
        out = brandlike  # e.g. "Rituximab Injection" containing only "Rituximab"
    seen, result = set(), []
    for o in out:
        k = normalize_generic(o)
        if k and k not in seen:
            seen.add(k)
            result.append(o)
    return "/".join(result) if result else None


# --------------------------------------------------------------------------- merge
def brand_base(name):
    """'Arbi 150 mg Tablet' -> 'arbi'"""
    w = re.findall(r"[a-z][a-z\-']+", str(name).lower())
    return w[0] if w else ""


def _effective_key(s):
    try:
        return pd.to_datetime(s, format="%d %b, %Y")
    except (ValueError, TypeError):
        return pd.Timestamp(0)



# =========================================================================== all countries
DATA_DIR = os.path.join(BASE, "data")
COLUMNS = ["brand", "generic", "gkey", "manufacturer", "pack", "strength", "skey", "form",
           "price", "status", "official", "source"]
CACHE_DIR = os.path.join(tempfile.gettempdir(), "altmed_sources")

SOURCES = {
    "IN": ("https://raw.githubusercontent.com/junioralive/Indian-Medicine-Dataset/main/DATA/indian_medicine_data.csv",
           "in_medicines.csv"),
    "BD": ("https://huggingface.co/datasets/ArnobBot/Medicine-Dataset-of-Bangladesh/resolve/main/medicine.csv",
           "bd_medicine.csv"),
    "US": ("https://download.open.fda.gov/drug/ndc/drug-ndc-0001-of-0001.json.zip", "us_ndc.json.zip"),
    "CA": ("https://www.canada.ca/content/dam/hc-sc/documents/services/drug-product-database/allfiles.zip",
           "ca_allfiles.zip"),
}

# Not medicines, or bundles, that carry a drug's generic name in the Pakistan data.
EXCLUDED_BRANDS = {
    "safty pins", "arrange product", "ftd genetic", "malaria day gift pack",
    "basic flood relief package", "mega flood relief package",
    "saniplast spot - antiseptic first aid bandage 20 pcs. pack pcs",
    # listed as denosumab, which exists only as a 60 mg / 120 mg injection (Prolia, Xgeva)
    "denile", "denile plus", "denum",
}

# Medicines that exist only as injections: a pharmacy row calling one of these a tablet or a
# 60 ml bottle has the wrong ingredient; a regulator row of one is always an injection.
INJECTION_ONLY = re.compile(
    r"\b(?:denosumab|insulin\w*|enoxaparin|ceftriaxone|cefotaxime|cefepime|meropenem|imipenem|amikacin|"
    r"liraglutide|dulaglutide|tirzepatide|teriparatide|filgrastim|pegfilgrastim|erythropoietin|epoetin|"
    r"rituximab|trastuzumab|bevacizumab|adalimumab)\b")
_INJECTION_PACK = re.compile(r"inj|vial|\bamp|\bpen|cartridge|pfs|syringe|infusion|solostar|optiset|"
                             r"flexpen|flextouch|kwikpen|^\s*(?:\d+\s*x\s*)?\d(?:\.\d+)?\s*ml\b", re.I)
MIN_PACK_PRICE = 5  # Rs; a pharmacy pack listed at or below this is a data error (e.g. 500 tablets for Rs 4)

_STR_RE = re.compile(r"((?:\d+(?:[.,]\d+)?|[.,]\d+))\s*(mg|mcg|µg|ug|gm|g|ml|iu|i\.u\.|%|units?|meq|mmol)(?![a-z])", re.I)
_UNIT_NAME = {"µg": "mcg", "ug": "mcg", "gm": "g", "i.u.": "iu", "unit": "iu", "units": "iu"}


def strengths(text):
    """'Amoxycillin (500mg) / Clavulanic Acid (125 mg)' -> ('500mg/125mg', '500mg/125mg')
    The key converts grams to mg so '1g' and '1000mg' compare equal."""
    shown, key = [], []
    for num, unit in _STR_RE.findall(str(text or "")):
        unit = _UNIT_NAME.get(unit.lower(), unit.lower())
        num = num.replace(",", ".")
        num = "0" + num if num.startswith(".") else num
        shown.append(f"{num}{unit}")
        value = float(num)
        if unit == "g":
            value, unit = value * 1000, "mg"
        key.append(f"{value:g}{unit}")
    if shown and all(s.endswith("ml") for s in shown):
        return "", ""  # a bottle volume ("125ml") is not a strength
    return "/".join(shown), "/".join(key)


def _clean(s):
    s = "" if s is None or (isinstance(s, float) and pd.isna(s)) else str(s)
    return re.sub(r"\s+", " ", s).strip()


def official_form(text):
    """Form from a regulator's dosage-form field: its main word decides ("CAPSULE, LIQUID FILLED" is a capsule)."""
    if not text:
        return None
    form = dosage_form(text.split(",")[0], "")
    return None if form == "Other" else form


def make_row(brand, generic, manufacturer, pack, price, status, source, strength_text="", form_text="",
             official=False):
    brand, generic = _clean(brand), _clean(generic)
    if not brand or not generic:
        return None
    parts, seen = [], set()   # list each ingredient once ("Paracetamol/Paracetamol")
    for part in re.split(r"\s*[/+]\s*", generic):
        k = normalize_generic(part)
        if part and k not in seen:
            seen.add(k)
            parts.append(part)
    generic = "/".join(parts)
    shown, key = strengths(strength_text)
    return {
        "brand": brand,
        "generic": generic,
        "gkey": normalize_generic(generic),
        "manufacturer": _clean(manufacturer),
        "pack": _clean(pack),
        "strength": shown,
        "skey": key,
        "form": official_form(form_text) or dosage_form(brand, pack),
        "price": round(float(price), 2) if price is not None and not pd.isna(price) and float(price) > 0 else None,
        "status": status,
        "official": 1 if official else 0,
        "source": source,
    }


def fetch(cc):
    url, name = SOURCES[cc]
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, name)
    if not os.path.exists(path):
        print(f"  downloading {url}", flush=True)
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=900) as r, open(path + ".part", "wb") as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
        os.replace(path + ".part", path)
    return path


# --------------------------------------------------------------------------- Pakistan
def build_pk(drap_cache, download_drap=True):
    """dawaai.pk + dvago.pk retail data (kept in data/PK.csv), plus DRAP official maximum retail prices.

    The pharmacy rows were scraped once and live only in data/PK.csv: a rebuild keeps them and
    re-adds the DRAP rows, so never delete PK.csv."""
    pk_file = os.path.join(DATA_DIR, "PK.csv")
    if not os.path.exists(pk_file):
        sys.exit("data/PK.csv is missing: it holds the dawaai.pk / dvago.pk pharmacy data - restore it first.")
    old = pd.read_csv(pk_file, keep_default_na=False)
    rows = [make_row(r["brand"], r["generic"], r["manufacturer"], r["pack"],
                     float(r["price"]) if str(r["price"]).strip() else None, r["status"], r["source"], r["brand"])
            for r in old[~old["source"].isin([SOURCE, EXTRA_SOURCE])].to_dict("records")
            if r["brand"].lower() not in EXCLUDED_BRANDS]
    rows = [r for r in rows if r]

    if download_drap:
        download(drap_cache)
    drap = []
    if os.path.exists(drap_cache):
        raw = load_cache(drap_cache)
        index = {}
        drap_rows(raw, rows, index)          # first pass: what DRAP says each brand contains
        rows = clean_pharmacy_rows(rows, index)
        drap = drap_rows(raw, rows)          # second pass against the corrected rows
    else:
        rows = clean_pharmacy_rows(rows, {})
    for r in drap:
        if INJECTION_ONLY.search(r["gkey"]):
            r["form"] = "Injection"          # "Mircera 75mcg PFS", insulin pens ... read as tablets
    return rows + drap + extra_rows()


def _maker_word(m):
    w = re.findall(r"[a-z]+", str(m).lower())
    return w[0] if w else ""


_ORAL_WORDS = re.compile(r"tablet|tab\b|capsule|cap\b|strip|syrup|suspension|sachet|drop", re.I)


def _injection_pack(brand, pack):
    """True when a brand/pack can be an injection: an ampoule, vial or pen, or a pack of 1-5 units
    ("Clexane 2's"); False for oral words, bottles of 10 ml or more, and packs of 6+ (tablet strips)."""
    text = f"{brand} {pack}"
    if _INJECTION_PACK.search(pack) or _INJECTION_PACK.search(brand):
        return True
    if _ORAL_WORDS.search(text):
        return False
    ml = re.search(r"(\d+(?:\.\d+)?)\s*ml", pack, re.I)
    if ml:
        return float(ml.group(1)) < 10
    count = 1
    for n in re.findall(r"\d+", pack):
        count *= int(n)
    return count <= 5


def _shares_ingredient(a, b):
    """True when two generic keys have an ingredient in common, allowing spelling variants
    ("beclometasone" / "beclomethasone")."""
    for x in a.split("/"):
        for y in b.split("/"):
            if x == y or x in y or y in x or 1 - _osa(x, y) / max(len(x), len(y)) >= 0.8:
                return True
    return False


def clean_pharmacy_rows(rows, drap_index):
    """Fix the scraped pharmacy rows (dawaai.pk / dvago.pk), whose ingredients were often guessed wrong:
    1. a brand DRAP registers with one composition sharing no ingredient with the row's -> DRAP's
       (e.g. Novidat, SAMI's ciprofloxacin, listed as nimesulide / paracetamol / doxycycline);
    2. an injection-only ingredient on a tablet or bottle -> the ingredient is wrong, the row is dropped;
       on an ampoule, vial or pen -> kept, shown as an injection;
    3. a pack price at or below MIN_PACK_PRICE -> price unknown."""
    out, stats = [], Counter()
    known = Counter(r["gkey"] for r in rows)   # a correction must be a composition other brands have
    for r in rows:
        base = brand_base(r["brand"])
        entries = drap_index.get(base, {}) if len(base) >= 4 else {}
        if entries:
            maker = _maker_word(r["manufacturer"])
            all_keys = {k for _, k in entries}
            fits = {k for m, k in entries if not maker or m == maker}
            key = next(iter(fits)) if len(fits) == 1 else None
            if len(fits) > 1:  # "Risek": omeprazole and omeprazole/sodium bicarbonate -> omeprazole
                common = set.intersection(*(set(k.split("/")) for k in fits))
                key = next((k for k in fits if set(k.split("/")) == common), None)
            if (key and r["gkey"] not in all_keys and known[key] >= 2
                    and not _shares_ingredient(r["gkey"], key)):
                r = dict(r, generic=drap_index[(base, key)], gkey=key)
                stats["ingredient corrected from DRAP"] += 1
        if INJECTION_ONLY.search(r["gkey"]) and r["form"] != "Injection":
            if _injection_pack(r["brand"], r["pack"]):
                r = dict(r, form="Injection")
                stats["form set to injection"] += 1
            else:
                stats["dropped: injection-only ingredient on a tablet/bottle"] += 1
                continue
        if r["price"] is not None and r["price"] <= MIN_PACK_PRICE:
            r = dict(r, price=None)
            stats["impossible price removed"] += 1
        out.append(r)
    print("  pharmacy data: " + (", ".join(f"{k} {v:,}" for k, v in stats.most_common()) or "nothing to fix"),
          flush=True)
    return out


EXTRA_SOURCE = "added by hand"
EXTRA_FILE = os.path.join(DATA_DIR, "PK_extra.csv")


def extra_rows():
    """Medicines typed into data/PK_extra.csv (new releases no source lists yet); re-added on every build.
    Columns: brand, generic, manufacturer, pack, strength, form, price (leave unknown cells empty)."""
    if not os.path.exists(EXTRA_FILE):
        return []
    rows = []
    for r in pd.read_csv(EXTRA_FILE, keep_default_na=False, dtype=str).to_dict("records"):
        price = r.get("price", "").strip()
        rows.append(make_row(r["brand"], r["generic"], r.get("manufacturer", ""), r.get("pack", ""),
                             float(price) if price else None, "listed", EXTRA_SOURCE,
                             r.get("strength", "") or r["brand"], r.get("form", "")))
    rows = [r for r in rows if r]
    print(f"  added by hand (data/PK_extra.csv): {len(rows)}", flush=True)
    return rows


def drap_rows(raw, base_rows, index=None):
    """DRAP rows not already in the pharmacy data. With `index`, also fills it for every readable row:
    index[brand base] = {(maker word, generic key)}, index[(brand base, generic key)] = generic name."""
    vocab = build_vocab({r["generic"] for r in base_rows})
    vocab_re = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(vocab, key=len, reverse=True)) + r")\b")
    # a DRAP row repeats a pharmacy row only when brand, ingredient and strength all agree
    existing = {(brand_base(r["brand"]), r["gkey"], r["skey"]) for r in base_rows}
    latest = {}
    for r in raw:  # newest price per registration + pack
        k = (r["reg_no"], r["pack_size"].lower())
        if k not in latest or _effective_key(r["effective"]) >= _effective_key(latest[k]["effective"]):
            latest[k] = r
    out, stats, seen = [], Counter(), set()
    for r in latest.values():
        if not r["price"] or r["price"] <= 0:
            stats["no price"] += 1
            continue
        biologic = bool(_BIOLOGIC.search(r["composition"] + " " + r["product"]))
        generic = (to_generic(r["composition"], vocab, vocab_re, r["product"], known_only=biologic)
                   or to_generic(r["product"], vocab, vocab_re, known_only=True))
        if not generic:
            stats["composition not readable"] += 1
            continue
        brand = _clean(r["product"])
        if not re.search(r"[a-z]{2}", brand, re.I):
            stats["no brand name"] += 1       # e.g. a spreadsheet number "0.941666666666667"
            continue
        gkey = normalize_generic(generic)
        if index is not None:
            base = brand_base(brand)
            index.setdefault(base, set()).add((_maker_word(r["manufacturer"]), gkey))
            index.setdefault((base, gkey), re.sub(r"\s*[()]\s*", "", generic))
            continue
        strength_text = brand if _STR_RE.search(brand) else " ".join(
            m.group(0) for m in _STR_RE.finditer(r["composition"]))
        if (brand_base(brand), gkey, strengths(strength_text)[1]) in existing:
            stats["already in pharmacy data"] += 1
            continue
        dup = (brand.lower(), gkey, r["pack_size"].lower())
        if dup in seen:
            continue
        seen.add(dup)
        row = make_row(brand, generic, r["manufacturer"], r["pack_size"], r["price"], "listed", SOURCE,
                       strength_text, official=True)
        if row:
            out.append(row)
    if index is not None:
        return out
    stats["added"] = len(out)
    print("  DRAP: " + ", ".join(f"{k} {v:,}" for k, v in stats.most_common()), flush=True)
    return out


# --------------------------------------------------------------------------- India
def build_in():
    df = pd.read_csv(fetch("IN"))
    price_col = [c for c in df.columns if c.lower().startswith("price")][0]
    rows = []
    for r in df.to_dict("records"):
        if bool(r.get("Is_discontinued")):
            continue
        comps = [c for c in (r.get("short_composition1"), r.get("short_composition2")) if _clean(c)]
        generic = "/".join(re.sub(r"\([^)]*\)", "", str(c)).strip() for c in comps)
        rows.append(make_row(r["name"], generic, r["manufacturer_name"], r["pack_size_label"], r[price_col],
                             "listed", "1mg.com (Indian Medicine Dataset, MIT)", " ".join(map(str, comps)),
                             f"{r['name']} {r['pack_size_label']}"))
    return [r for r in rows if r]


# --------------------------------------------------------------------------- Bangladesh
_BD_PACK_PRICE = re.compile(r"\(([^:()]+):\s*৳\s*([\d,]+(?:\.\d+)?)\)")
_BD_UNIT_PRICE = re.compile(r"^\s*([^:]+):\s*৳\s*([\d,]+(?:\.\d+)?)")


def build_bd():
    df = pd.read_csv(fetch("BD"))
    rows = []
    for r in df.to_dict("records"):
        if str(r.get("type", "")).lower() != "allopathic":
            continue
        container = _clean(r.get("package container"))
        # unit price everywhere (per tablet / per bottle) so brands compare fairly
        m = _BD_UNIT_PRICE.search(container)
        unit, price = (m.group(1).strip(), float(m.group(2).replace(",", ""))) if m else ("", None)
        pk = _BD_PACK_PRICE.search(container)
        # price is for one tablet ("Unit Price") or one bottle/ampoule ("60 ml bottle"); pack shows what is sold
        if unit.lower() == "unit price":
            pack = pk.group(1).strip() if pk else "1 unit"
        else:
            pack = unit + (f" ({pk.group(1).strip()})" if pk else "")
        rows.append(make_row(r["brand name"], r["generic"], r["manufacturer"], pack, price, "listed",
                             "medex.com.bd (Medicine Dataset of Bangladesh, MIT)", r.get("strength"),
                             str(r["dosage form"])))
    return [r for r in rows if r]


# --------------------------------------------------------------------------- USA
_US_TYPES = {"HUMAN PRESCRIPTION DRUG", "HUMAN OTC DRUG"}
_US_APPROVED = {"ANDA", "NDA", "BLA", "NDA AUTHORIZED GENERIC", "OTC MONOGRAPH DRUG", "OTC MONOGRAPH FINAL",
                "OTC MONOGRAPH NOT FINAL"}
_US_SKIP = re.compile(r"sanitiz|wipe|hand rub|antiseptic hand|toothpaste|lip balm|mouthwash", re.I)


def _lit(v):
    """Some fields arrive as Python-literal strings; parse them safely (literals only)."""
    import ast
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return ast.literal_eval(v)
        except (ValueError, SyntaxError):
            return []
    return v or []


def build_us():
    import zipfile
    with zipfile.ZipFile(fetch("US")) as z:
        data = json.loads(z.read(z.namelist()[0]).decode("utf-8"))["results"]
    rows, seen = [], set()
    for r in data:
        if r.get("product_type") not in _US_TYPES or r.get("marketing_category") not in _US_APPROVED:
            continue
        brand = _clean(r.get("brand_name"))
        if not brand or _US_SKIP.search(brand):
            continue
        if brand.islower() or brand.isupper():   # "ADVIL" / "good sense ibuprofen" -> "Advil" / "Good Sense Ibuprofen"
            brand = " ".join(w[:1].upper() + w[1:] for w in brand.lower().split())
        ingredients = _lit(r.get("active_ingredients"))
        names = [i.get("name", "") for i in ingredients if isinstance(i, dict)]
        if not names or any(n.lower() in ("alcohol", "isopropyl alcohol", "ethyl alcohol") for n in names):
            continue
        generic = "/".join(n.title() for n in names)
        strength_text = " ".join(str(i.get("strength", "")).split("/")[0] if str(i.get("strength", "")).endswith("/1")
                                 else str(i.get("strength", "")) for i in ingredients if isinstance(i, dict))
        packs = _lit(r.get("packaging"))
        # "1 BOTTLE in 1 CARTON (50580-309-01) > 24 TABLET, FILM COATED in 1 BOTTLE" -> "24 tablet, film coated in 1 bottle"
        pack = packs[0].get("description", "") if packs else ""
        pack = re.sub(r"\s*\([^)]*\)", "", re.split(r"\s+[/>]\s+", pack)[-1]).strip()
        routes = " ".join(_lit(r.get("route")) or [])
        row = make_row(brand, generic, r.get("labeler_name"), pack.lower(), None, "listed",
                       "US FDA NDC Directory", strength_text,
                       f"{(r.get('dosage_form') or '').split(',')[0]} {routes}")
        if not row:
            continue
        k = (row["brand"].lower(), row["gkey"], row["skey"], row["form"], row["manufacturer"].lower())
        if k in seen:
            continue
        seen.add(k)
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- Canada
def build_ca():
    import io
    import zipfile
    cols = {
        "drug": ["DRUG_CODE", "PRODUCT_CATEGORIZATION", "CLASS", "DRUG_IDENTIFICATION_NUMBER", "BRAND_NAME",
                 "DESCRIPTOR", "PEDIATRIC_FLAG", "ACCESSION_NUMBER", "NUMBER_OF_AIS", "LAST_UPDATE_DATE",
                 "AI_GROUP_NO", "CLASS_F", "BRAND_NAME_F", "DESCRIPTOR_F"],
        "comp": ["DRUG_CODE", "MFR_CODE", "COMPANY_CODE", "COMPANY_NAME", "COMPANY_TYPE", "ADDRESS_MAILING_FLAG",
                 "ADDRESS_BILLING_FLAG", "ADDRESS_NOTIFICATION_FLAG", "ADDRESS_OTHER", "SUITE_NUMBER",
                 "STREET_NAME", "CITY_NAME", "PROVINCE", "COUNTRY", "POSTAL_CODE", "POST_OFFICE_BOX",
                 "PROVINCE_F", "COUNTRY_F"],
        "ingred": ["DRUG_CODE", "ACTIVE_INGREDIENT_CODE", "INGREDIENT", "INGREDIENT_SUPPLIED_IND", "STRENGTH",
                   "STRENGTH_UNIT", "STRENGTH_TYPE", "DOSAGE_VALUE", "BASE", "DOSAGE_UNIT", "NOTES",
                   "INGREDIENT_F", "STRENGTH_UNIT_F", "STRENGTH_TYPE_F", "DOSAGE_UNIT_F"],
        "form": ["DRUG_CODE", "PHARM_FORM_CODE", "PHARMACEUTICAL_FORM", "PHARMACEUTICAL_FORM_F"],
        "route": ["DRUG_CODE", "ROUTE_OF_ADMINISTRATION_CODE", "ROUTE_OF_ADMINISTRATION",
                  "ROUTE_OF_ADMINISTRATION_F"],
        "status": ["DRUG_CODE", "CURRENT_STATUS_FLAG", "STATUS", "HISTORY_DATE", "STATUS_F", "LOT_NUMBER",
                   "EXPIRATION_DATE"],
        "package": ["DRUG_CODE", "UPC", "PACKAGE_SIZE_UNIT", "PACKAGE_TYPE", "PACKAGE_SIZE",
                    "PRODUCT_INFORMATION", "PACKAGE_SIZE_UNIT_F", "PACKAGE_TYPE_F"],
    }
    tables = {}
    with zipfile.ZipFile(fetch("CA")) as z:
        names = {n.lower(): n for n in z.namelist()}
        for t, c in cols.items():
            fname = names.get(f"{t}.txt")
            if not fname:
                tables[t] = pd.DataFrame(columns=c)
                continue
            raw = z.read(fname).decode("utf-8", errors="replace")
            df = pd.read_csv(io.StringIO(raw), header=None, dtype=str, keep_default_na=False)
            df = df.iloc[:, :len(c)]
            df.columns = c[:df.shape[1]]
            tables[t] = df
    drug = tables["drug"]
    drug = drug[drug["CLASS"].str.strip().str.lower() == "human"]
    status = tables["status"]
    status = status[status["CURRENT_STATUS_FLAG"].str.strip().str.upper() == "Y"]
    marketed = set(status.loc[status["STATUS"].str.strip().str.upper() == "MARKETED", "DRUG_CODE"])
    drug = drug[drug["DRUG_CODE"].isin(marketed)]
    company = dict(zip(tables["comp"]["DRUG_CODE"], tables["comp"]["COMPANY_NAME"]))
    form = tables["form"].groupby("DRUG_CODE")["PHARMACEUTICAL_FORM"].first().to_dict()
    route = tables["route"].groupby("DRUG_CODE")["ROUTE_OF_ADMINISTRATION"].first().to_dict()
    pack = {}
    for r in tables["package"].to_dict("records"):
        pack.setdefault(r["DRUG_CODE"], f"{r['PACKAGE_SIZE']} {r['PACKAGE_SIZE_UNIT']} {r['PACKAGE_TYPE']}".strip())
    ingr = defaultdict(list)
    for r in tables["ingred"].to_dict("records"):
        name = re.sub(r"\s*\(.*?\)", "", r["INGREDIENT"]).strip()  # "NORTRIPTYLINE (NORTRIPTYLINE HCL)"
        ingr[r["DRUG_CODE"]].append((name, f"{r['STRENGTH']} {r['STRENGTH_UNIT']}"))
    rows = []
    for r in drug.to_dict("records"):
        parts = ingr.get(r["DRUG_CODE"])
        if not parts:
            continue
        generic = "/".join(p[0].title() for p in parts)
        strength_text = " ".join(p[1] for p in parts)
        rows.append(make_row(r["BRAND_NAME"].title() if r["BRAND_NAME"].isupper() else r["BRAND_NAME"],
                             generic, company.get(r["DRUG_CODE"], "").title(), pack.get(r["DRUG_CODE"], "").lower(),
                             None, "listed", "Health Canada Drug Product Database", strength_text,
                             f"{form.get(r['DRUG_CODE'], '').split(',')[0]} {route.get(r['DRUG_CODE'], '')}"))
    return [r for r in rows if r]


# --------------------------------------------------------------------------- main
BUILDERS = {"IN": build_in, "BD": build_bd, "US": build_us, "CA": build_ca}


def save(cc, rows):
    os.makedirs(DATA_DIR, exist_ok=True)
    df = pd.DataFrame(rows, columns=COLUMNS)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df = df.drop_duplicates(subset=["brand", "gkey", "manufacturer", "pack", "strength", "price"])
    df.to_csv(os.path.join(DATA_DIR, f"{cc}.csv"), index=False)
    priced = df["price"].notna().sum()
    print(f"  {cc}: {len(df):,} medicines ({priced:,} with price, {df['gkey'].nunique():,} generics)", flush=True)
    return len(df)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("countries", nargs="*", default=["PK", "IN", "BD", "US", "CA"])
    ap.add_argument("--drap-cache", default=os.path.join(tempfile.gettempdir(), "altmed_drap_pages.jsonl"))
    ap.add_argument("--no-drap-download", action="store_true", help="use only what the DRAP cache holds")
    a = ap.parse_args()
    total = 0
    for cc in [c.upper() for c in a.countries]:
        print(f"Building {cc} ...", flush=True)
        try:
            rows = build_pk(a.drap_cache, not a.no_drap_download) if cc == "PK" else BUILDERS[cc]()
        except Exception as e:  # one failing source must not stop the others
            print(f"  {cc} skipped: {e}", flush=True)
            continue
        total += save(cc, rows)
    print(f"Done: {total:,} medicines. Run gen_apk.py to update the Android app.")


if __name__ == "__main__":
    main()
