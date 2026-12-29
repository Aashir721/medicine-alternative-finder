"""Web interface (Flask). Run: python app.py  ->  http://127.0.0.1:5000"""
import os
import re

from flask import Flask, abort, redirect, render_template, request, send_from_directory

from main import (BASE_DIR, COUNTRIES, DEFAULT_COUNTRY, INFO_AGE_SECTIONS, INFO_KEY_SECTIONS, INFO_SECTIONS,
                  INFO_SOURCES, INFO_TEXT, NO_SAVING_REASONS, NO_STATUS_NOTE, RELEASE_LABELS, ROUTE_LABELS, SAFETY_NOTE,
                  STATUS_LABELS, UNIT_LABELS, FinderPool, available_countries, as_points, info_view)

template_dir = os.path.join(BASE_DIR, "templates")
static_dir = os.path.join(BASE_DIR, "static")
# The offline page (the generated JavaScript engine) and its data files, built by gen_apk.py for the Android app.
OFFLINE_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "Android_App", "android_app", "www"))
app = Flask(__name__, template_folder=template_dir, static_folder=static_dir, static_url_path="/static")
app.jinja_env.globals.update(INFO_SECTIONS=INFO_SECTIONS, INFO_SOURCES=INFO_SOURCES, INFO_AGE_SECTIONS=INFO_AGE_SECTIONS,
                          INFO_KEY_SECTIONS=INFO_KEY_SECTIONS, as_points=as_points,
                          INFO_TEXT=INFO_TEXT, SAFETY_NOTE=SAFETY_NOTE, info_view=info_view,
                          RELEASE_LABELS=RELEASE_LABELS, ROUTE_LABELS=ROUTE_LABELS, STATUS_LABELS=STATUS_LABELS,
                          UNIT_LABELS=UNIT_LABELS, NO_SAVING_REASONS=NO_SAVING_REASONS, NO_STATUS_NOTE=NO_STATUS_NOTE)

app.config["MAX_CONTENT_LENGTH"] = 64 * 1024   # the only form is a short search; larger requests get 413

# The page uses inline scripts and handlers, hence 'unsafe-inline'. connect-src lists the three drug-information
# services the page may call from the browser (the same ones as DrugInfoFetcher).
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
       "connect-src 'self' https://api.fda.gov https://connect.medlineplus.gov https://en.wikipedia.org; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")   # the searched medicine is in the URL
    resp.headers.setdefault("Content-Security-Policy", CSP)
    return resp


pool = FinderPool()
pool.get(DEFAULT_COUNTRY)  # load the default country at start-up; others load on first use
VIEWS = ("cheapest", "popular", "all")


def offline_available():
    return os.path.isfile(os.path.join(OFFLINE_DIR, "index.html"))


def build_view(res, view):
    """Rows are (record, tier) pairs: tier is "exact" / "comparable" for a brand search, None for a generic one."""
    exact_ids = {id(b) for b in res["exact"]} if res["exact"] is not None else set()
    tagged = [(b, ("exact" if id(b) in exact_ids else "comparable") if res["original"] else None)
              for b in res["brands"]]
    popular = [row for row in tagged if row[0]["popular"]]
    if view == "popular" and popular:
        shown, title = popular[:5], f"Top {min(5, len(popular))} - {res['popular_label']}"
    elif view == "all":
        shown, title = tagged, f"All {len(tagged)} Alternatives"
    else:
        view = "cheapest"
        shown, title = tagged[:10], f"Top {min(10, len(tagged))}"
    return {"rows": shown, "title": title, "view": view, "popular_count": len(popular)}


def stats_for(mf):
    return {"medicines": len(mf.records), "manufacturers": mf.manufacturer_count,
            "generics": len(mf.all_generics), "country": mf.country_name}


@app.route("/", methods=["GET", "POST"])
def home():
    src = request.form if request.method == "POST" else request.args
    query = src.get("medicine", "").strip()[:100]
    view = src.get("view", "cheapest")
    view = view if view in VIEWS else "cheapest"
    # The user picks the country first (search box, or the "Your details" form); no silent default.
    country = src.get("country", "").strip().upper()
    country = country if country in available_countries() else None
    mf = pool.get(country) if country else None

    result = shown = None
    error = ""
    suggestions = []
    if query and not mf:
        error = "Please select your country first, then search for the medicine."
    elif query:
        result = mf.search(query)
        if result is None:
            error = f"No medicine found matching '{query}' in {mf.country_name}"
            suggestions = mf.suggestions(query)
        else:
            shown = build_view(result, view)

    countries = [(cc, COUNTRIES[cc]["name"]) for cc in available_countries()]
    return render_template("index.html", result=result, shown=shown, query=query, error=error,
                           suggestions=suggestions, stats=stats_for(mf) if mf else None, country=country,
                           countries=countries, currency=mf.currency if mf else "",
                           offline_available=offline_available())


@app.route("/sw.js")
def service_worker():
    # Served from the site root so the worker's scope covers the whole app.
    resp = send_from_directory(static_dir, "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/offline")
def offline_redirect():
    return redirect("/offline/")


@app.route("/offline/")
def offline_page():
    """The page that searches inside the browser (no server needed once it and a country's data are cached)."""
    if not offline_available():
        abort(404)
    resp = send_from_directory(OFFLINE_DIR, "index.html", mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/offline/data/<cc>.json")
def offline_data(cc):
    if not re.fullmatch(r"[A-Z]{2}", cc) or cc not in available_countries():
        abort(404)
    data_dir = os.path.join(OFFLINE_DIR, "data")
    if not os.path.isfile(os.path.join(data_dir, f"{cc}.json")):
        abort(404)
    resp = send_from_directory(data_dir, f"{cc}.json", mimetype="application/json")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/health")
def health():
    mf = pool.get(DEFAULT_COUNTRY)
    return {"status": "ok", "countries": available_countries(), **stats_for(mf)}


if __name__ == "__main__":
    print("Starting web interface...")
    print("Open http://127.0.0.1:5000 in your browser")
    app.run(host="127.0.0.1", port=5000, debug=False)
