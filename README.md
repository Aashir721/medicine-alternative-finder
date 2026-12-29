# Medicine Alternative Finder

[![Tests](https://github.com/Aashir721/medicine-alternative-finder/actions/workflows/tests.yml/badge.svg)](https://github.com/Aashir721/medicine-alternative-finder/actions/workflows/tests.yml)
![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20Web%20%7C%20Android-informational)

Find cheaper brands with the same active ingredient, for 385,069 medicines in 5 countries (Pakistan, India, Bangladesh, United States, Canada), on Windows desktop, in the browser and on Android.

> **Information only, not medical advice.** Always confirm a change of medicine with a doctor or pharmacist (see [Medical safety](#medical-safety)).

## Screenshots
| Web app: start page | Web app: results for Panadol |
|---|---|
| ![Web app start page](docs/screenshots/web-home.png) | ![Web app results for Panadol](docs/screenshots/web-results.png) |

| Android page (as shown in the APK): results for Panadol, dark mode at phone width |
|---|
| ![Android offline page, dark mode at phone width](docs/screenshots/offline-page-mobile-dark.png) |

The screenshots were taken on 2026-12-18 in headless Chrome with online drug-information lookups switched off, using a test profile ("Test"). The third image is the browser's `/offline/` page at phone width, which is the same page the APK shows.

## Features
- **Search** - type a brand (Panadol) or generic (paracetamol); exact names, prefixes and typos are matched.
- **Did you mean** - a name that is not found shows up to 5 close brand names to tap.
- **Alternatives** - every brand with the same generic, cheapest first; out-of-stock brands are hidden when others exist.
- **Same dosage form** - a searched brand is compared only with the same form (tablets with tablets, syrups with syrups), the same release type (standard, extended/modified, delayed) and the same route (eye, ear, mouth...).
- **Exact match / Comparable** - exact match = same ingredients, strength, form, release and route; comparable = the same but another or unlisted strength (check with a pharmacist).
- **Same strength** - typing a strength (Dolo 650, Novidat 500mg) lists only that strength; a plain name (Dolo) lists all strengths.
- **Pakistan data checks** - on every rebuild the pharmacy listings are checked against DRAP: an ingredient that contradicts DRAP's registration for the same brand and maker is corrected (e.g. Novidat = ciprofloxacin), injection-only medicines listed as tablets are removed, and impossible prices (Rs 5 or less per pack) are cleared.
- **Savings** - per tablet/capsule (per ml for liquids): your brand's unit price minus the cheapest unit price among exact matches, times the tablets in your pack. No saving is shown when your medicine has no strength, price or readable pack size.
- **Tablet first** - a plain brand name (Augmentin) opens its tablet when there is one, preferring the standard-release tablet over an extended/delayed-release one.
- **Drug info** - uses and side effects from short app-written summaries (offline) or the US FDA label; warnings, precautions and pregnancy/breastfeeding text quoted from one US FDA label (oral form preferred), About from MedlinePlus, else Wikipedia (supplementary). Each section shows its source and date. Both apps; saved after the first lookup (refreshed after 180 days, misses retried after 7). No doses are shown. Uses and side effects are shown first as short points; the other sections follow the price list under "More about".
- **Country first** - you must choose your country before searching; change it any time from the Country box (the choice is remembered).
- **Your details** - on first open the app asks name, age and country (required) and city (optional); kept on this device only (not encrypted) and never leave it; the desktop launcher hands your name and age once to the app's own local server (127.0.0.1) on the same computer; drug-information lookups send only the generic (ingredient) name to openFDA / MedlinePlus / Wikipedia; no account or password (see Privacy).
- **Age note** - for children (under 12) and older adults (65+) the results show a safety reminder and, when the label has it, the label's pediatric or geriatric text.
- **No AI model** - matching is rule-based (text and edit distance); no machine-learning model is used.
- **Works offline** - on Android all searching works without internet; in the browser, the "Offline version" link at the bottom of the web page stores the search after one online visit per country (verified in headless Chrome with Pakistan and `Novidat 500mg`; other browsers and countries were not tried). Drug label information still needs internet.

## Countries and data
| Country | Medicines | Prices | Source (licence) |
|---|---|---|---|
| Pakistan (PK) | 33,240 | Rs, per pack | dawaai.pk + dvago.pk pharmacy listings; DRAP official price list (public); a few added by hand |
| India (IN) | 246,063 | ₹, per pack | Indian Medicine Dataset, 1mg.com (MIT) |
| Bangladesh (BD) | 21,219 | ৳, per unit | Medicine Dataset of Bangladesh, MedEx (MIT) |
| United States (US) | 73,369 | none | US FDA National Drug Code Directory (public domain) |
| Canada (CA) | 11,178 | none | Health Canada Drug Product Database (Open Government Licence) |

- **Other countries** - pick the closest list; generic (active ingredient) names are the same worldwide.
- **No prices (US, CA)** - the official lists have no prices, so brands are listed by name, big manufacturers first.

## The two apps
The project has two separate parts, each in its own folder with its own README.

| Folder | What it is | Runs on | Needs internet |
|---|---|---|---|
| [`Python_App/`](Python_App/README.md) | Search engine, web app, command-line app, data builder, tests | Windows (tested); opens in your browser | Not to search. Drug label information needs it. First run needs it once to install packages. |
| [`Android_App/`](Android_App/README.md) | Capacitor project that builds the Android APK | Android 7.0 or newer | Not to search (all 5 countries are inside the APK). Drug label information needs it. |

**How they relate:**
- `Python_App/main.py` is the search engine. `Python_App/gen_apk.py` turns its logic and data into the offline page and writes it to `Android_App/android_app/www/` (and a copy to `android/app/src/main/assets/public/`). Gradle packs that into the APK.
- The web app (`app.py`) serves the same `www/` files at `/offline/`, so the browser's Offline version and the APK use one page.
- The tests `test_parity.py` and `test_js_runtime.py` check that the Android page and the Python search give the same results.

```
Python_App/main.py (engine) + data/*.csv
        |  gen_apk.py
        v
Android_App/android_app/www/  (+ copy in android/app/src/main/assets/public/)
        |                                   |
        | app.py serves it at /offline/     | Gradle (gradlew assembleDebug)
        v                                   v
  browser Offline version            releases/AltMedRecommender.apk
```

### Libraries and versions
| Library | Version | Used for |
|---|---|---|
| Python 3 | tested with 3.13 | Language of the desktop app |
| pandas | 3.1.2 (needs >= 2.0) | Reading and building the medicine CSV files |
| Flask | 3.1.3 (needs >= 3.0) | Web server and HTML pages |
| Jinja2 / Werkzeug | 3.1.6 / 3.1.9 | Installed with Flask (templates and HTTP) |
| tkinter | bundled with Python | The `run_project.py` window |
| Capacitor (core, android, cli) | 8.4.1 | Wraps the web page into an Android app |
| Android Gradle Plugin / Gradle | 8.13.0 / 8.14.3 | Builds the APK |
| Android SDK | compile/target 36, min 24 (Android 7.0) | Android platform |
| Java (JDK) | 21 | Needed by Gradle |

## Quick start
**Python app (Windows)**

```powershell
git clone https://github.com/Aashir721/medicine-alternative-finder.git
cd medicine-alternative-finder
python run_project.py
```

1. Install Python 3 with tkinter (tested with Python 3.13).
2. Double-click `run_project.py` in this folder (or run `python run_project.py`). On the first run it creates `Python_App\.venv` and installs the packages (one time, needs internet). The medicine data ships with the project.
3. Enter your name, age and country, press **Start**; the finder opens in your browser. Close the small window to stop.
4. Other ways to start it (command line, fixed port) are in [Python_App/README.md](Python_App/README.md).

**Android app**
1. The APK is not included in this repository. Build it as described in [Android_App/README.md](Android_App/README.md) (version 2.4, debug-signed, Android 7.0 or newer).
2. Copy the APK to the phone, allow installing from unknown sources for the file manager or browser you use, and open the file.
3. Searching needs no internet; drug label information does.

## Project structure
```
Medicine Alternative Finder/
  README.md                 this file: overview and map
  run_project.py            double-click launcher for the Python app
  .gitignore
  docs/
    screenshots/            the 3 images used in this README
  Python_App/               Python app: engine, web app, CLI, data, tests (see its README)
    main.py  app.py  run.py  drug_knowledge.py  build_data.py  gen_apk.py  benchmark.py
    data/  templates/  static/  tests/
    .venv/  user_profile.json  drug_info_cache.json   (local only, not in git)
  Android_App/              Android app (see its README)
    altmed.keystore         private signing key (local only, not in git)
    android_app/            Capacitor project: www/ (generated page), android/ (Gradle)
```
Folder names such as `Python_App/` and `Android_App/` are kept as they are because the build tools, tests and the Python environment depend on them. Caches such as `__pycache__/` and `android/app/build/` are rebuilt automatically.

## Tests
`cd Python_App`, then `.venv\Scripts\python -m unittest discover -s tests` (218 tests, about 60 to 90 seconds). `tests/test_js_runtime.py` runs the page's JavaScript search under Node.js and compares it with the Python search for all 5 countries; it is skipped when Node.js is not installed (set the `NODE` variable to its path if it is not found). The test list is in [Python_App/README.md](Python_App/README.md).

## Privacy
- **Where your details live** - name, age, city and country are saved on this device only (browser storage on the web and Android; name, age and country also in `Python_App/user_profile.json` for the desktop launcher), not encrypted, and never leave it. There is no account or password, and no contact-number field (an old value from the former field is deleted the next time the page loads).
- **Desktop launcher** - `run_project.py` passes your name and age once to the app's own local server (`127.0.0.1`, this computer only) in the page address; the page stores them and removes them from the address bar, but that one request can appear in the local server's console log.
- **Drug-information lookups** - when you open drug information online, the app sends only the generic (ingredient) name to openFDA (api.fda.gov), MedlinePlus (connect.medlineplus.gov) and Wikipedia; no name, age, city or medicine brand. Those services can see the computer's internet address, as with any web request. The Android search itself sends nothing.
- **Saved answers** - `Python_App/drug_info_cache.json` (and the same kind of store on Android) holds only generic names and the public text received; it also shows which generics were looked up.
- **Delete your details** - delete `Python_App/user_profile.json` and `Python_App/drug_info_cache.json`, clear the site data of the web page, or clear the app's storage / uninstall the app on Android.

## Medical safety
- **Information only** - this app compares products and quotes public sources; it is not medical advice and does not replace a doctor or pharmacist.
- **No dosing** - the app shows no doses or dosing instructions. Label text for warnings, precautions and pregnancy/breastfeeding is quoted from US labels (openFDA) and may differ from the pack you hold or from your country's label.
- **Like for like** - an alternative must have the same ingredients, dosage form, release type (standard, extended/modified, delayed) and route, and the same salt for the few salts kept apart; none of these is ever relaxed.
- **Exact match vs Comparable** - only an exact match (same strength too) is used for a saving. A Comparable product has another or an unlisted strength: verify with a pharmacist before switching.
- **Age and pregnancy notes** - the children (under 12) and older-adult (65+) notes are reminders; label excerpts appear only when the label has them. No pregnancy field is stored; pregnancy text is only quoted from a label, otherwise a general reminder is shown.
- **Data can be wrong** - names, strengths, packs, prices and stock come from pharmacy websites and regulators and contain mistakes. The release type is read from the product name or pack text, so an extended-release product without such a marker cannot be recognised.

## Limitations
- **Prices** - shown per pack (per unit in Bangladesh) with a unit price where the pack size could be read; sources differ (e.g. dawaai.pk prices one strip), and rows whose pack size could not be read are listed after the others. Compare strength before switching.
- **Price dates** - prices are as listed when each dataset was made; shops may charge differently today.
- **Drug info online** - label warnings, precautions and pregnancy text need internet the first time for each medicine; some generics (e.g. local mixtures) have no entry in any source. Label text is quoted as published (US labels) and may differ from the pack you hold.
- **Android build** - the APK is a debug-signed build (debuggable); a release build needs the keystore passwords (see [Android_App/README.md](Android_App/README.md)).
- **Data errors** - the data comes from pharmacy websites and regulators and has some mistakes; always confirm with a doctor or pharmacist.
- **Android testing** - owner-reported working on one phone; no emulator or automated device test.

## Definitions
- **Brand** - a trade name of a medicine, e.g. Panadol.
- **Generic** - the active ingredient(s) of a medicine, e.g. Paracetamol.
- **Alternative** - another brand with exactly the same generic(s).
- **Generic key** - the generic in a standard spelling (salts removed, synonyms joined, ingredients sorted) used to group brands; a few clinically distinct salts are kept apart when comparing (see `_KEEP_SALTS`).
- **Strength** - the amount of each ingredient, e.g. 500mg or 875mg/125mg.
- **Dosage form** - Tablet/Capsule, Liquid, Injection, Cream/Gel, Drops, Nasal spray, Sachet, Inhaler, Patch, Suppository, Topical or Other.
- **Official price** - a maximum retail price set by the regulator (DRAP, Pakistan).
- **Well-known makers (Pakistan, hand-made list) / Major manufacturers (most products in this dataset)** - the app's "popular" view; not a popularity, sales or quality ranking.

## Documentation
- [Python App README](Python_App/README.md) - run, files, tests, data update.
- [Android App README](Android_App/README.md) - install, files, build.

## Future project
**Seat Belt and Helmet Validation** - a web app that checks photos and videos for seat belts and helmets and reads number plates, with a person making the final decision. Not published yet.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md).

## License
No license has been chosen yet. Data licences are listed per source above.
