import json
import os
import socket
import tempfile
import unittest

import fixtures  # noqa: F401  (sets sys.path)
import app as webapp
import run
from fixtures import fixture_finder, row
from flask import render_template
from main import INFO_TEXT, NO_SAVING_REASONS, NO_STATUS_NOTE, SAFETY_NOTE

webapp.pool.drug_info.online = False   # no network lookups in tests
# an empty cache in a temporary place: tests neither depend on nor touch the real drug_info_cache.json
_CACHE_DIR = tempfile.TemporaryDirectory()
webapp.pool.drug_info.cache = {}
webapp.pool.drug_info.cache_path = os.path.join(_CACHE_DIR.name, "drug_info_cache.json")


class WebApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = webapp.app.test_client()

    def get(self, url, **params):
        resp = self.client.get(url, query_string=params)
        body = resp.get_data(as_text=True)
        resp.close()   # send_file responses (e.g. /sw.js) hold the file open until closed
        return resp, body

    def test_basic_pages(self):
        for url in ("/", "/health", "/sw.js"):
            resp, _ = self.get(url)
            self.assertEqual(resp.status_code, 200, url)

    def test_release_search_shows_label_and_hides_other_release(self):
        # view=all since Prompt 3: rows are ranked by unit price, which moves "Xormet XR" past the first 10.
        resp, body = self.get("/", medicine="Glucophage XR", country="PK", view="all")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("extended/modified release", body)
        self.assertNotIn('<span class="brand-name">Xormet</span>', body)   # the plain (standard release) brand
        self.assertIn("Xormet XR", body)

    def test_not_found(self):
        _, body = self.get("/", medicine="zzqqxx", country="PK")
        self.assertIn("No medicine found", body)

    def test_country_required(self):
        _, body = self.get("/", medicine="panadol")
        self.assertIn("select your country first", body)

    def test_views(self):
        for view in ("all", "popular"):
            resp, _ = self.get("/", medicine="panadol", country="PK", view=view)
            self.assertEqual(resp.status_code, 200, view)

    def test_popular_view_labels(self):
        _, body = self.get("/", medicine="Tylenol", country="US", view="popular")
        self.assertIn("Major manufacturers", body)
        _, body = self.get("/", medicine="Panadol", country="PK")
        self.assertIn("Well-known makers", body)
        self.assertIn("In stock", body)
        self.assertIn("Availability unknown", body)

    def test_all_listed_source_shows_one_note_not_row_tags(self):
        _, body = self.get("/", medicine="Dolo 650", country="IN")
        self.assertNotIn("Availability unknown", body)
        self.assertIn(NO_STATUS_NOTE, body)

    def test_exact_tier_and_unit_prices(self):
        _, body = self.get("/", medicine="Novidat 500mg", country="PK")
        self.assertIn("Exact match", body)
        self.assertIn("tablet/capsule", body)
        self.assertIn("Ciloxon", body)

    def test_comparable_tier_and_reason(self):
        _, body = self.get("/", medicine="Panadol", country="PK")
        self.assertIn("Comparable", body)
        self.assertIn(NO_SAVING_REASONS["original_no_strength"][:60], body)

    def test_old_popular_wording_is_gone(self):
        for name in ("templates/index.html", "gen_apk.py", "main.py"):
            with open(os.path.join(fixtures.APP_DIR, name), encoding="utf-8") as f:
                text = f.read()
            for old in ("Top 5 Popular", "Popular 5", "Popular brands (well-known makers)", "[p]opular"):
                self.assertNotIn(old, text, name)

    def test_panadol_card_offline(self):
        _, body = self.get("/", medicine="Panadol", country="PK")
        self.assertIn("Fever reduction", body)                       # curated text works offline
        self.assertIn("Summary written for this app", body)          # ... and says what it is
        self.assertIn(INFO_TEXT["pregnancy_reminder"], body)
        self.assertIn(INFO_TEXT["pregnancy_reminder_label"], body)
        self.assertIn(INFO_TEXT["offline"], body)
        self.assertIn(SAFETY_NOTE, body)
        self.assertNotIn("Always consult" + " your doctor", body)

    def test_card_render_sources_age_escape(self):
        info = {"gkey": "paracetamol", "status": "ok", "about": "paracetamol", "about_text": "About text",
                "uses": "Uses <script>alert(1)</script>", "side_effects": None, "warnings": "Warning text",
                "precautions": None, "pregnancy": "Pregnancy: label text", "child_use": "Child text",
                "older_use": "Older text", "fetched": "2026-12-18",
                "sources": {"about_text": "medlineplus", "uses": "fda", "warnings": "fda", "pregnancy": "fda",
                            "child_use": "fda", "older_use": "fda"},
                "fda": {"name": "ACETAMINOPHEN", "route": "oral", "date": "2026-01-02"},
                "links": {"fda": "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=x",
                          "medlineplus": "https://medlineplus.gov/druginfo/meds/a1.html"}}
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("B", "Paracetamol", 80, "10's", "500mg")]
        with fixture_finder(rows) as mf, webapp.app.test_request_context():
            res = mf.search("Orig", fetch_info=False)
            res["drug_info"] = info
            body = render_template("index.html", result=res, shown=webapp.build_view(res, "cheapest"), query="Orig",
                                   error="", suggestions=[], stats=webapp.stats_for(mf), country="PK",
                                   countries=[("PK", "Pakistan")], currency="Rs")
        # one "Source:" line for each of: About, Uses, Warnings, Pregnancy, Children, Older adults
        self.assertEqual(body.count('class="section-src">Source:'), 6)
        self.assertIn("label for ACETAMINOPHEN (oral); label dated 2026-01-02; retrieved 2026-12-18", body)
        self.assertIn('data-age-info="child" hidden', body)
        self.assertIn('data-age-info="older" hidden', body)
        self.assertNotIn("<script>alert(1)", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertIn("Full label (DailyMed)", body)
        self.assertIn(SAFETY_NOTE, body)

    def render(self, info):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"), row("B", "Paracetamol", 80, "10's", "500mg")]
        with fixture_finder(rows) as mf, webapp.app.test_request_context():
            res = mf.search("Orig", fetch_info=False)
            res["drug_info"] = info
            return render_template("index.html", result=res, shown=webapp.build_view(res, "cheapest"), query="Orig",
                                   error="", suggestions=[], stats=webapp.stats_for(mf), country="PK",
                                   countries=[("PK", "Pakistan")], currency="Rs")

    def test_key_cards_first_and_nothing_dropped(self):
        info = {"gkey": "paracetamol", "status": "ok", "about": "paracetamol", "about_text": "About text",
                "uses": "Pain relief:\n- Headache\n- Fever", "side_effects": "Common:\n- Nausea <i>x</i>\n- Rash\n"
                "Do NOT use with nitrates (heart medications)", "warnings": "Warning text", "precautions": "Care text",
                "pregnancy": "Pregnancy: label text", "child_use": "Child text", "older_use": None, "fetched": "2026-12-18",
                "sources": {"about_text": "curated", "uses": "curated", "side_effects": "curated", "warnings": "fda",
                            "precautions": "fda", "pregnancy": "fda", "child_use": "fda"},
                "fda": {"name": "ACETAMINOPHEN", "route": "oral", "date": "2026-01-02"}, "links": {}}
        body = self.render(info)
        key, results, more = (body.index('<section class="drug-key"'), body.index('<section class="results"'),
                              body.index('<section class="drug-info"'))
        self.assertLess(key, results)
        self.assertLess(results, more)
        key_html, more_html = body[key:results], body[more:]
        self.assertEqual(key_html.count('<div class="key-card'), 2)
        self.assertIn('<p class="pt-head">Pain relief</p>', key_html)
        self.assertEqual(key_html.count("<li>"), 5)   # Headache, Fever, Nausea, Rash, the nitrates line
        self.assertIn("<li>Do NOT use with nitrates (heart medications)</li>", key_html)
        self.assertIn("Nausea &lt;i&gt;x&lt;/i&gt;", key_html)
        self.assertEqual(key_html.count('class="section-src">Source:'), 2)
        # the key sections are not repeated in the "More about" card; everything else still is
        for label in ("Uses", "Side effects"):
            self.assertNotIn(f'<div class="section-label">{label}</div>', more_html)
        for text in ("About text", "Warning text", "Care text", "Pregnancy: label text", "Child text"):
            self.assertIn(text, more_html)
        self.assertIn('data-age-info="child" hidden', more_html)
        self.assertIn(SAFETY_NOTE, more_html)
        # no information at all, or no key sections: no key cards, the page still renders
        self.assertNotIn('class="drug-key"', self.render(None))
        no_key = self.render(dict(info, uses=None, side_effects=None))
        self.assertNotIn('class="drug-key"', no_key)
        self.assertIn("Warning text", no_key)
        self.assertEqual(self.render(dict(info, side_effects=None)).count('<div class="key-card'), 1)

    def test_accurate_web_wording(self):
        _, body = self.get("/")   # first page: the rules list and the lede
        self.assertIn("Other brands with the same active ingredients, form, release and route", body)
        self.assertIn("cheapest per tablet or ml first where prices are listed", body)
        self.assertNotIn("same active ingredient, strength and form", body)
        self.assertIn("<strong>Exact matches first</strong> when you search a brand", body)
        self.assertIn("where prices are listed</li>", body)
        self.assertNotIn("Description, warnings and pregnancy information", self.render({"status": "ok", "uses": "x"}))

    def test_all_out_of_stock_page(self):
        rows = [row("Orig", "Paracetamol", 100, "10's", "500mg"),
                row("A", "Paracetamol", 80, "10's", "500mg", status="out_of_stock"),
                row("B", "Paracetamol", 70, "10's", "500mg", status="out_of_stock")]
        with fixture_finder(rows) as mf, webapp.app.test_request_context():
            res = mf.search("Orig", fetch_info=False)
            body = render_template("index.html", result=res, shown=webapp.build_view(res, "cheapest"), query="Orig",
                                   error="", suggestions=[], stats=webapp.stats_for(mf), country="PK",
                                   countries=[("PK", "Pakistan")], currency="Rs")
        self.assertIn("marked out of stock", body)
        self.assertNotIn("out-of-stock hidden", body)


class OfflinePage(unittest.TestCase):
    """/offline/ serves the generated JavaScript page and its data; sw.js stores them for use without the server."""

    @classmethod
    def setUpClass(cls):
        cls.client = webapp.app.test_client()
        cls.www = webapp.OFFLINE_DIR

    def fetch(self, url):
        resp = self.client.get(url)
        data = resp.get_data()
        resp.close()
        return resp, data

    def read(self, *parts):
        with open(os.path.join(self.www, *parts), "rb") as f:
            return f.read()

    @unittest.skipUnless(os.path.isfile(os.path.join(webapp.OFFLINE_DIR, "index.html")), "generated page missing")
    def test_page_and_data_are_served(self):
        resp = self.client.get("/offline")
        resp.close()
        self.assertIn(resp.status_code, (301, 302, 307, 308))
        self.assertTrue(resp.headers["Location"].endswith("/offline/"))
        resp, data = self.fetch("/offline/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.headers["Content-Type"].startswith("text/html"))
        self.assertEqual(resp.headers["Cache-Control"], "no-cache")
        self.assertEqual(data, self.read("index.html"))
        resp, data = self.fetch("/offline/data/PK.json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.headers["Content-Type"].startswith("application/json"))
        self.assertEqual(data, self.read("data", "PK.json"))

    def test_bad_data_names_are_404(self):
        for url in ("/offline/data/XX.json", "/offline/data/pk.json", "/offline/data/..%2Fapp.py",
                    "/offline/data/PK.csv", "/offline/data/PK.json/x", "/offline/data/%2e%2e%2findex.html"):
            resp, _ = self.fetch(url)
            self.assertEqual(resp.status_code, 404, url)

    def test_without_generated_page(self):
        with tempfile.TemporaryDirectory() as empty:
            old, webapp.OFFLINE_DIR = webapp.OFFLINE_DIR, empty
            try:
                resp, _ = self.fetch("/offline/")
                self.assertEqual(resp.status_code, 404)
                resp, _ = self.fetch("/offline/data/PK.json")
                self.assertEqual(resp.status_code, 404)
                resp, body = self.fetch("/")
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn(b"/offline/", body)
            finally:
                webapp.OFFLINE_DIR = old

    @unittest.skipUnless(os.path.isfile(os.path.join(webapp.OFFLINE_DIR, "index.html")), "generated page missing")
    def test_home_links_to_offline_version(self):
        _, body = self.fetch("/")
        self.assertIn(b'href="/offline/"', body)
        self.assertIn(b"Offline version", body)
        self.assertIn(b"drug label information still needs internet", body)

    def test_service_worker_rules(self):
        _, data = self.fetch("/sw.js")
        sw = data.decode("utf-8")
        self.assertIn('const CACHE = "altmed-v4"', sw)
        self.assertNotIn("altmed-v3", sw)
        self.assertIn("caches.delete(k)", sw)                                   # older caches are removed
        self.assertIn('cache.add(OFFLINE_PAGE).catch(() => {})', sw)           # install cannot fail on it
        self.assertIn('/offline/data/', sw)
        self.assertIn('/static/', sw)
        self.assertIn("!url.search", sw)                                        # result pages are not stored
        self.assertLess(sw.index("caches.match(OFFLINE_PAGE)"), sw.index("caches.match(e.request)"))
        self.assertLess(sw.index("caches.match(e.request)"), sw.index('caches.match("/")'))

    def test_manifest_description(self):
        resp, data = self.fetch("/static/manifest.json")
        self.assertIn(b"Pakistan, India, Bangladesh, US, Canada", data)


class SecurityHeaders(unittest.TestCase):
    """Every response carries the same protective headers (set in app.py)."""

    @classmethod
    def setUpClass(cls):
        cls.client = webapp.app.test_client()

    def test_every_response_has_the_headers(self):
        urls = ["/", "/health", "/sw.js", "/static/manifest.json", "/no-such-page", "/offline/data/XX.json"]
        if webapp.offline_available():
            urls.append("/offline/")
        for url in urls:
            resp = self.client.get(url)
            resp.close()
            h = resp.headers
            self.assertEqual(h.get("X-Content-Type-Options"), "nosniff", url)
            self.assertEqual(h.get("X-Frame-Options"), "DENY", url)
            self.assertEqual(h.get("Referrer-Policy"), "no-referrer", url)
            csp = h.get("Content-Security-Policy", "")
            for part in ("default-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'",
                         "form-action 'self'", "https://api.fda.gov", "https://connect.medlineplus.gov",
                         "https://en.wikipedia.org"):
                self.assertIn(part, csp, url)

    def test_headers_also_on_a_search_result(self):
        resp = self.client.get("/", query_string={"medicine": "panadol", "country": "PK"})
        resp.close()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")


class InputValidation(unittest.TestCase):
    """Odd input never causes an error page; oversized requests are refused."""

    @classmethod
    def setUpClass(cls):
        cls.client = webapp.app.test_client()

    def get(self, **params):
        resp = self.client.get("/", query_string=params)
        body = resp.get_data(as_text=True)
        resp.close()
        return resp, body

    def test_very_long_query_is_cut(self):
        resp, body = self.get(medicine="a" * 5000, country="PK")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("a" * 101, body)
        self.assertIn('value="' + "a" * 100 + '"', body)

    def test_unicode_queries(self):
        for q in ("\u092a\u0948\u0930\u093e\u0938\u093f\u091f\u093e\u092e\u094b\u0932", "\u00dcn\u00efc\u00f8de", "\U0001F48A", "\u00e9"):
            resp, body = self.get(medicine=q, country="PK")
            self.assertEqual(resp.status_code, 200, q)
            self.assertIn("No medicine found", body, q)

    def test_markup_in_query_is_escaped(self):
        resp, body = self.get(medicine="<script>alert(1)</script>", country="PK")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_unknown_country_asks_to_choose(self):
        msg = "Please select your country first, then search for the medicine."
        resp, body = self.get(medicine="panadol", country="ZZ")
        self.assertEqual(resp.status_code, 200)
        _, with_country = self.get(medicine="panadol", country="PK")
        # the same sentence is also in the page's script, so compare with a page that has no error
        self.assertEqual(body.count(msg), with_country.count(msg) + 1)

    def test_lowercase_country_is_accepted(self):
        resp, body = self.get(medicine="panadol", country="pk")
        self.assertEqual(resp.status_code, 200)
        _, upper = self.get(medicine="panadol", country="PK")
        self.assertEqual(body, upper)
        self.assertIn("Panadol", body)

    def test_unknown_view_means_cheapest(self):
        resp, body = self.get(medicine="panadol", country="PK", view="<x>")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("<x>", body)
        _, cheapest = self.get(medicine="panadol", country="PK", view="cheapest")
        self.assertEqual(body, cheapest)

    def test_post_works_and_big_post_is_refused(self):
        resp = self.client.post("/", data={"medicine": "panadol", "country": "PK"})
        resp.close()
        self.assertEqual(resp.status_code, 200)
        resp = self.client.post("/", data={"medicine": "x" * (64 * 1024 + 1), "country": "PK"})
        resp.close()
        self.assertEqual(resp.status_code, 413)


class Launcher(unittest.TestCase):
    """run.py helpers (the server itself is not started)."""

    def test_free_port_is_usable(self):
        port = run.find_free_port()
        self.assertTrue(1024 <= port <= 65535)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", port))

    def test_wait_for_server_gives_up_when_nothing_listens(self):
        self.assertFalse(run.wait_for_server(run.find_free_port(), timeout=0.6))


class PrivacyAndAndroidConfig(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(fixtures.APP_DIR, *parts), encoding="utf-8") as f:
            return f.read()

    def test_no_phone_number_is_asked_or_kept(self):
        profile = self.read("static", "profile.js")
        self.assertNotIn("pf-phone", profile)
        self.assertNotIn("Phone number", profile)
        self.assertNotIn("v.phone", profile)
        self.assertIn("delete p.phone", profile)                    # an older stored phone number is removed
        self.assertNotIn("old.phone", self.read("templates", "index.html"))
        self.assertIn("(not encrypted)", profile)
        page = os.path.join(webapp.OFFLINE_DIR, "index.html")
        if os.path.isfile(page):
            with open(page, encoding="utf-8") as f:
                text = f.read()
            self.assertNotIn("pf-phone", text)
            self.assertNotIn("Phone number", text)
        with open(os.path.join(fixtures.APP_DIR, "..", "README.md"), encoding="utf-8") as f:
            self.assertNotRegex(f.read(), r"(?i)\bphone number|, phone|phone and city")

    def test_privacy_wording_is_accurate(self):
        """The launcher passes name and age to the local server, so "never sent anywhere" would be untrue."""
        texts = [self.read("static", "profile.js"), self.read("..", "README.md")]
        page = os.path.join(webapp.OFFLINE_DIR, "index.html")
        if os.path.isfile(page):
            with open(page, encoding="utf-8") as f:
                texts.append(f.read())
        for text in texts:
            self.assertNotIn("never sent anywhere", text)
            self.assertIn("never leave it", text)

    def test_android_settings(self):
        android = os.path.join(fixtures.APP_DIR, "..", "Android_App", "android_app")
        with open(os.path.join(android, "android", "app", "src", "main", "AndroidManifest.xml"), encoding="utf-8") as f:
            self.assertIn('android:allowBackup="false"', f.read())
        with open(os.path.join(android, "capacitor.config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(cfg["server"]["androidScheme"], "https")
        self.assertNotIn("allowNavigation", cfg["server"])
        self.assertFalse(cfg["server"].get("cleartext", False))


if __name__ == "__main__":
    unittest.main()
