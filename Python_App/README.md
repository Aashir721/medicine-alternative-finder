# Python App (desktop, web and command line)

This folder holds the **Python side** of Medicine Alternative Finder: the search engine, the web app, the command-line app, the medicine data, the data builder, the generator for the Android page, and all automated tests.

It is one half of the project. The other half is the Android app in [`../Android_App/`](../Android_App/README.md). For the overview, screenshots, privacy and medical-safety notes, see the main [README](../README.md).

## What it does
- **Search engine** (`main.py`): finds every brand with the same active ingredient, dosage form, release type and route, cheapest first, for 385,069 medicines in 5 countries (Pakistan, India, Bangladesh, United States, Canada).
- **Web app** (`app.py`, `run.py`): a Flask web page with a country box, search, results, key cards for uses and side effects, and drug information. It also serves the browser "Offline version" at `/offline/`.
- **Command-line app** (`main.py`): the same search in a text window.
- **Data builder** (`build_data.py`): downloads the public datasets and rebuilds `data/<country>.csv`.
- **Android page generator** (`gen_apk.py`): turns the same search logic and data into the offline page used by the Android app.
- **Tests** (`tests/`): 218 automated tests.

## Requirements
- **Windows** is the tested platform. Other operating systems were not tested.
- **Python 3 with tkinter** (tested with Python 3.13.14). tkinter is only needed for the `../run_project.py` window.
- **Packages** listed in `requirements.txt`: pandas (needs 2.0 or newer) and Flask (needs 3.0 or newer). Installed and tested: pandas 3.1.2, Flask 3.1.3 (with Jinja2 3.1.6 and Werkzeug 3.1.9).
- You do not install these by hand. The first run of `../run_project.py` creates the folder `.venv` here and installs the packages (one time, needs internet).
- The medicine data ships with the project, so no download is needed to search.

## Run it
| What you want | Command (run inside this folder, `Python_App`) |
|---|---|
| Easiest: window that asks name, age and country, then opens the browser | Double-click `../run_project.py` (or run `python ../run_project.py`) |
| Web app on a free port, opens the browser by itself | `.venv\Scripts\python run.py` |
| Same, but open a given page first | `.venv\Scripts\python run.py "/?country=IN"` |
| Web app on the fixed address http://127.0.0.1:5000 | `.venv\Scripts\python app.py` or `.venv\Scripts\python main.py web` |
| Command-line app | `.venv\Scripts\python main.py` (add `--dark` for colours) |

- **Stop** the web app by closing its window (or pressing Ctrl+C).
- **Command-line commands:** `country <code>` (for example `country IN`), `list` (show the countries), `clear`, `help`, `q` (quit). Anything else you type is searched as a brand or generic name.
- **Web pages:** `/` (search; GET or POST), `/offline/` (search in the browser; `/offline` redirects there), `/offline/data/<cc>.json` (country data for that page), `/sw.js` (service worker), `/health` (status check), `/static/...` (icons, scripts, manifest).
- The web server only listens on this computer (127.0.0.1).

## Which file is where
### Code
| File | What it contains |
|---|---|
| `main.py` | The search engine (countries, matching, alternatives, dosage forms, pricing, FDA drug information) and the command-line app. |
| `app.py` | Flask web server: search page with country choice, `/offline/`, `/sw.js`, `/health`. Serves the Android page from `../Android_App/android_app/www`. |
| `run.py` | Starts the web app on a free port and opens the browser. |
| `drug_knowledge.py` | Short uses and side-effect summaries for 45 common generics, and the generic-name normalizer. |
| `build_data.py` | Downloads the public datasets and builds `data/<country>.csv` (run it again to update). |
| `gen_apk.py` | The bridge to the Android app. Writes the offline page (`index.html`) and one data file per country (`data/<CC>.json`) into two folders: `../Android_App/android_app/www/` and `../Android_App/android_app/android/app/src/main/assets/public/`. |
| `benchmark.py` | Measures load time, memory and search speed (offline, writes no files). |
| `requirements.txt` | The Python packages to install (pandas, flask). |
| `app_icon.ico` | Icon of the `../run_project.py` window. |

### Data, web page and icons
| File or folder | What it contains |
|---|---|
| `data/PK.csv`, `IN.csv`, `BD.csv`, `US.csv`, `CA.csv` | The medicines of each country (brand, generic, maker, pack, strength, form, price, status). |
| `data/PK_extra.csv` | Pakistan medicines added by hand (5 rows; new releases not yet in any source). Merged in on every rebuild. |
| `templates/index.html` | Layout of the web page (country, search box, results, drug information, dark mode). |
| `static/manifest.json` | Web app manifest, so the site can be installed on a phone. |
| `static/profile.js` | The "Your details" form (name, age, city, country), saved on the device. Shared by the web and Android pages. |
| `static/sw.js` | Service worker (cache `altmed-v4`): when the server cannot be reached it opens the stored `/offline/` page. |
| `static/icon_48.png`, `icon_72.png`, `icon_96.png`, `icon_144.png`, `icon_192.png`, `icon_512.png` | App icons. |

### Tests (218 in total)
| File | Tests | What it checks |
|---|---|---|
| `tests/test_alternatives.py` | 18 | Which brands count as alternatives, and in what order. |
| `tests/test_app.py` | 35 | Web routes, security headers, input limits, README privacy and safety wording. |
| `tests/test_classification.py` | 10 | Dosage form, release type and route detection. |
| `tests/test_drug_info.py` | 48 | Drug information, bullet points and caching (network blocked, replies mocked). |
| `tests/test_js_runtime.py` | 13 | Runs the Android page's JavaScript under Node.js and compares it with the Python search. |
| `tests/test_matching.py` | 11 | Name search, typos and suggestions. |
| `tests/test_normalization.py` | 15 | Generic names, salts and strengths. |
| `tests/test_parity.py` | 13 | The Android page and the Python engine give the same results. |
| `tests/test_performance.py` | 11 | The faster loading and search give identical results. |
| `tests/test_pricing.py` | 44 | Unit prices, savings, availability and printed output. |
| `tests/fixtures.py` | - | Small made-up data used by the tests. |
| `tests/js_engine_harness.js` | - | Helper that runs the page's JavaScript under Node.js. |

### Created on your computer only (not in git)
| File or folder | What it is |
|---|---|
| `.venv/` | The Python environment made by `../run_project.py` (safe to delete; it is rebuilt). |
| `user_profile.json` | Your name, age and country, remembered by `../run_project.py` (safe to delete). |
| `drug_info_cache.json` | Saved online drug-information answers (safe to delete). A temporary `drug_info_cache.json.tmp` can appear while it is being written. |
| `__pycache__/` | Python's compiled files (rebuilt automatically). |

## Run the tests and the speed check
- **Tests:** `.venv\Scripts\python -m unittest discover -s tests` (218 tests, about 60 to 90 seconds). The 13 tests in `tests/test_js_runtime.py` need Node.js; they are skipped when it is not installed (set the `NODE` variable to its path if it is not found).
- **Speed:** `.venv\Scripts\python benchmark.py` (all countries, about 2 to 5 minutes; add `--countries IN PK --runs 1 --queries 30` for a quick run). It uses no network and changes no file.

## Update the medicine data
1. **Rebuild:** `.venv\Scripts\python build_data.py` (all countries) or `.venv\Scripts\python build_data.py IN US` (some). Downloads are cached in `%TEMP%\altmed_sources`.
2. **Pakistan:** the DRAP price list is crawled politely (resumable, about an hour). Add `--no-drap-download` to reuse the last crawl.
3. **Keep `data/PK.csv`:** it is the only copy of the dawaai.pk and dvago.pk pharmacy data.
4. **Add a new Pakistan medicine:** add a line to `data/PK_extra.csv` (brand, generic, maker, pack, strength, form, price; leave unknown cells empty), then run `build_data.py PK --no-drap-download`.
5. **Then refresh the Android and browser-offline page:** see the next section.

## Refresh the Android and browser-offline page
After any change to the data or the search code, run `.venv\Scripts\python gen_apk.py`. It rewrites the offline page and the five country data files in both Android folders (see the table above). The browser "Offline version" at `/offline/` serves the same files. To make a new APK from them, follow [`../Android_App/README.md`](../Android_App/README.md). `gen_apk.py` does not build the APK itself, and `../run_project.py` does not either.

## More
- [Main README](../README.md): overview, screenshots, privacy, medical safety, limitations.
- [Android App README](../Android_App/README.md): how the APK is built.
