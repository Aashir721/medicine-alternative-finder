"""Drug information (Prompt 4): label parsing, label choice, sources, cache, safety text.
No network: urllib's urlopen is replaced by a function that fails the test, DrugInfoFetcher._get_json is a
router over fake responses, and the cache file is always a temporary one (never drug_info_cache.json)."""
import contextlib
import datetime
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
from unittest import mock

import fixtures  # noqa: F401  (sets sys.path)
import main
from drug_knowledge import get_curated
from fixtures import fixture_finder, points_corpus, row
from main import (CACHE_KEYS, FDA_SECTIONS, INFO_TEXT, SAFETY_NOTE, DrugInfoFetcher, as_points, info_view,
                  print_results, source_line)

T0 = datetime.datetime(2026, 12, 18, 12, 0, tzinfo=datetime.timezone.utc).timestamp()
DAY = 86400
SET_ID = "12345678-1234-1234-1234-123456789abc"

PLR_RX = {
    "openfda": {"generic_name": ["METFORMIN HYDROCHLORIDE"], "route": ["ORAL"]},
    "set_id": SET_ID, "effective_time": "20260102",
    "indications_and_usage": ["1 INDICATIONS AND USAGE Foo is indicated for glycemic control ( 1.1 )"],
    "adverse_reactions": ["6 ADVERSE REACTIONS Diarrhea and nausea were common ( 6.1 )"],
    "boxed_warning": ["WARNING: LACTIC ACIDOSIS Postmarketing cases have occurred"],
    "warnings_and_cautions": ["5 WARNINGS AND PRECAUTIONS Liver injury has been reported ( 5.1 )"],
    "contraindications": ["4 CONTRAINDICATIONS Severe renal impairment"],
    "use_in_specific_populations": ["8 USE IN SPECIFIC POPULATIONS 8.1 Pregnancy Risk Summary Preg text here. "
                                    "8.2 Lactation Risk Summary Lact text here. 8.4 Pediatric Use Ped text here. "
                                    "8.5 Geriatric Use Old text here. 8.6 Renal Impairment Not shown"],
}
OTC = {
    "openfda": {"generic_name": ["BUDESONIDE"], "route": ["NASAL"]},
    "purpose": ["Purpose Nasal allergy"],
    "indications_and_usage": ["Uses temporarily relieves sneezing"],
    "warnings": ["Warnings Do not use in children under 6 Ask a doctor before use if you have glaucoma "
                 "Stop use and ask a doctor if you have a rash If pregnant or breast-feeding, ask a health "
                 "professional before use. Keep out of reach of children. Extra warning text"],
    "do_not_use": ["Do not use in children under 6"],
    "ask_doctor": ["Ask a doctor before use if you have glaucoma"],
    "stop_use": ["Stop use and ask a doctor if you have a rash"],
    "pregnancy_or_breast_feeding": ["If pregnant or breast-feeding, ask a health professional before use."],
    "keep_out_of_reach_of_children": ["Keep out of reach of children."],
}
MEDLINE = {"feed": {"entry": [{"title": {"_value": "Foo"}, "summary": {"_value": "<p>MedlinePlus about text.</p>"},
                               "link": [{"href": "https://medlineplus.gov/druginfo/meds/a1.html?x=1"}]}]}}
WIKI = {"type": "standard", "description": "medication", "extract": "Foo is a medication used to treat things.",
        "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Foo"}}}


def label(route, uses, **extra):
    return dict({"openfda": {"generic_name": ["FOO"], "route": route}, "indications_and_usage": [uses]}, **extra)


class Router:
    """Stands in for DrugInfoFetcher._get_json: first route whose key is in the (decoded) URL wins."""

    def __init__(self, routes=(), default=(None, True)):
        self.routes, self.default, self.urls = list(routes), default, []

    def __call__(self, url):
        url = urllib.parse.unquote(url)
        self.urls.append(url)
        return next((resp for key, resp in self.routes if key in url), self.default)


def fda(*labels):
    return {"results": list(labels)}, True


RX = "HUMAN PRESCRIPTION DRUG"
OTCT = "HUMAN OTC DRUG"


class Base(unittest.TestCase):
    def setUp(self):
        guard = mock.patch("urllib.request.urlopen", side_effect=AssertionError("network used in a test"))
        self.urlopen = guard.start()
        self.addCleanup(guard.stop)
        self.addCleanup(lambda: self.assertEqual(self.urlopen.call_count, 0))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "cache.json")
        self.now = T0
        patch = mock.patch("main._now", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)

    def fetcher(self, router=None, online=True):
        f = DrugInfoFetcher(online=online, cache_path=self.path)
        f._get_json = router or Router()
        return f

    def saved(self):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)


class CleanerTests(Base):
    def test_clean_strips_heading_keeps_text(self):
        clean = DrugInfoFetcher._clean_fda_text
        self.assertEqual(clean("1 INDICATIONS AND USAGE Foo is indicated ( 1.1 )"), "Foo is indicated")
        self.assertEqual(clean("8 USE IN SPECIFIC POPULATIONS X"), "X")
        self.assertEqual(clean("Warnings Liver warning: Y"), "Liver warning: Y")
        self.assertEqual(clean("5 WARNINGS AND PRECAUTIONS 5.1 Hepatotoxicity"), "5.1 Hepatotoxicity")
        self.assertEqual(clean("Use with caution in kidney disease"), "Use with caution in kidney disease")
        self.assertEqual(clean("Pregnancy Category C"), "Pregnancy Category C")
        self.assertIsNone(clean("1 INDICATIONS AND USAGE"))
        self.assertIsNone(clean(""))

    def test_clean_keeps_sentences_that_start_with_a_heading_word(self):
        clean = DrugInfoFetcher._clean_fda_text
        for text in ("Pregnancy may cause harm to the fetus", "Lactation studies have not been conducted.",
                     "Pregnancy/breast-feeding warning: If pregnant", "Precautions should be taken in renal impairment.",
                     "Contraindications known hypersensitivity"):
            self.assertEqual(clean(text), text)
        self.assertEqual(clean("8.1 Pregnancy Risk Summary X"), "Risk Summary X")
        self.assertEqual(clean("Nursing Mothers It is not known"), "It is not known")
        self.assertEqual(clean("Uses temporarily relieves minor aches"), "temporarily relieves minor aches")

    def test_clean_removes_xrefs_and_truncates(self):
        clean = DrugInfoFetcher._clean_fda_text
        self.assertEqual(clean("Risk of harm ( 5.1 , 5.2 ) [see Warnings and Precautions (5.3)] is known"),
                         "Risk of harm is known")
        long = clean("word " * 1000)
        self.assertLessEqual(len(long), 2003)
        self.assertTrue(long.endswith("..."))


class LabelSections(Base):
    def test_plr_rx_label_sections(self):
        f = self.fetcher(Router([(RX, fda(PLR_RX))]))
        info = f.fetch("testdrug")
        self.assertEqual(info["status"], "ok")
        self.assertEqual(info["uses"], "Foo is indicated for glycemic control")
        self.assertEqual(info["side_effects"], "Diarrhea and nausea were common")
        self.assertTrue(info["warnings"].startswith("Boxed warning: "))
        self.assertTrue(info["precautions"].startswith("Contraindications (do not use): Severe renal impairment"))
        self.assertTrue(info["pregnancy"].startswith("Pregnancy: "))
        self.assertIn("\nBreastfeeding: ", info["pregnancy"])
        self.assertTrue(info["child_use"] and info["older_use"])
        for key in ("uses", "side_effects", "warnings", "precautions", "pregnancy", "child_use", "older_use"):
            self.assertEqual(info["sources"][key], "fda", key)

    def test_boxed_warning_kept_with_warnings_and_cautions(self):
        info = self.fetcher(Router([(RX, fda(PLR_RX))])).fetch("testdrug")
        lines = info["warnings"].split("\n")
        self.assertEqual(lines[0], "Boxed warning: WARNING: LACTIC ACIDOSIS Postmarketing cases have occurred")
        self.assertEqual(lines[1], "Liver injury has been reported")

    def test_lactation_and_pediatric_excerpts(self):
        info = self.fetcher(Router([(RX, fda(PLR_RX))])).fetch("testdrug")
        self.assertEqual(info["pregnancy"], "Pregnancy: Risk Summary Preg text here.\n"
                                            "Breastfeeding: Risk Summary Lact text here.")
        self.assertEqual(info["child_use"], "Ped text here.")
        self.assertEqual(info["older_use"], "Old text here.")
        self.assertNotIn("Not shown", info["older_use"])
        # a label without the marker simply has no excerpt
        self.assertEqual(DrugInfoFetcher()._fda_sections({"use_in_specific_populations": ["nothing here"]}), {})

    def test_otc_mapping_no_duplication(self):
        info = self.fetcher(Router([(OTCT, fda(OTC))])).fetch("budesonide")
        self.assertEqual(info["warnings"], "Extra warning text")
        for field in ("do_not_use", "stop_use", "pregnancy_or_breast_feeding"):
            self.assertNotIn(OTC[field][0], info["warnings"])
        self.assertEqual(info["precautions"], "Do not use in children under 6\n"
                                              "Ask a doctor before use if you have glaucoma\n"
                                              "Stop use and ask a doctor if you have a rash\n"
                                              "Keep out of reach of children.")
        self.assertEqual(info["pregnancy"], OTC["pregnancy_or_breast_feeding"][0])

    def test_no_dosage_field_is_used(self):
        used = {f for parts in FDA_SECTIONS.values() for _, fields in parts for f in fields}
        self.assertNotIn("dosage_and_administration", used)
        self.assertNotIn("information_for_patients", used)


class LabelChoice(Base):
    def test_oral_label_preferred(self):
        eye = label(["OPHTHALMIC"], "Eye use only")
        oral = label(["ORAL"], "Oral use", set_id=SET_ID, effective_time="20260102")
        info = self.fetcher(Router([(RX, fda(eye, oral))])).fetch("foo")
        self.assertEqual(info["uses"], "Oral use")
        self.assertEqual(info["fda"]["route"], "oral")
        self.assertIn("label for FOO (oral)", source_line(info, "uses"))

    def test_rx_iv_vs_otc_oral(self):
        iv = label(["INTRAVENOUS"], "IV use")
        oral = label(["ORAL"], "OTC oral use")
        info = self.fetcher(Router([(RX, fda(iv)), (OTCT, fda(oral))])).fetch("foo")
        self.assertEqual(info["uses"], "OTC oral use")
        # nothing oral anywhere: the prescription label is used
        info = self.fetcher(Router([(RX, fda(iv)), (OTCT, fda(label(["TOPICAL"], "Cream")))])).fetch("bar")
        self.assertEqual(info["uses"], "IV use")

    def test_homeopathic_labels_ignored(self):
        homeo = label(["ORAL"], "HPUS homeopathic remedy")
        info = self.fetcher(Router([(RX, fda(homeo))])).fetch("foo")
        self.assertIsNone(info["uses"])

    def test_links_only_with_valid_set_id(self):
        good = self.fetcher(Router([(RX, fda(label(["ORAL"], "A", set_id=SET_ID)))])).fetch("foo")
        self.assertEqual(good["links"]["fda"], main.DAILYMED + SET_ID)
        bad = self.fetcher(Router([(RX, fda(label(["ORAL"], "A", set_id="../x")))])).fetch("foo2")
        self.assertNotIn("fda", bad["links"])


class FdaQuery(Base):
    def test_salt_variants_in_query(self):
        router = Router()
        self.fetcher(router).fetch("tramadol")
        fda_urls = [u for u in router.urls if "api.fda.gov" in u]
        self.assertTrue(fda_urls)
        self.assertTrue(all("TRAMADOL HYDROCHLORIDE" in u for u in fda_urls[:2]))
        self.assertEqual(len(router.urls), 4 * len(DrugInfoFetcher.candidates("tramadol")))   # one call per source

    def test_minerals_and_combos_no_variants(self):
        router = Router()
        self.fetcher(router).fetch("zinc")
        zinc = [u for u in router.urls if "api.fda.gov" in u]
        self.assertTrue(zinc)
        self.assertTrue(all(" OR " not in u and "ZINC SULFATE" not in u and "ZINC SODIUM" not in u for u in zinc))
        router = Router()
        self.fetcher(router).fetch("amoxicillin/clavulanate")
        combo = [u for u in router.urls if "api.fda.gov" in u and "AMOXICILLIN AND CLAVULANATE" in u]
        self.assertTrue(combo)
        self.assertTrue(all(" OR " not in u for u in combo))

    def test_quotes_and_backslashes_removed_from_names(self):
        self.assertEqual(DrugInfoFetcher._fda_names('zinc"\\ x')[0], "zinc x")


class Sources(Base):
    def test_about_medline_over_wikipedia(self):
        info = self.fetcher(Router([(RX, fda(PLR_RX)), ("medlineplus", (MEDLINE, True)), ("wikipedia", (WIKI, True))])
                            ).fetch("foo")
        self.assertEqual(info["about_text"], "MedlinePlus about text.")
        self.assertEqual(info["sources"]["about_text"], "medlineplus")
        self.assertEqual(info["links"]["medlineplus"], "https://medlineplus.gov/druginfo/meds/a1.html")
        self.assertNotIn("wikipedia", info["links"])
        # without MedlinePlus, Wikipedia supplies the About text (and only that)
        info = self.fetcher(Router([(RX, fda(PLR_RX)), ("wikipedia", (WIKI, True))])).fetch("foo2")
        self.assertEqual(info["sources"]["about_text"], "wikipedia")
        self.assertEqual({k for k, v in info["sources"].items() if v == "wikipedia"}, {"about_text"})

    def test_wikipedia_only_supplementary(self):
        info = self.fetcher(Router([("wikipedia", (WIKI, True))])).fetch("foo")
        self.assertEqual(info["sources"], {"about_text": "wikipedia"})
        for key in ("uses", "side_effects", "warnings", "precautions", "pregnancy", "child_use", "older_use"):
            self.assertIsNone(info[key])
        view = info_view(info, "Foo")
        self.assertEqual(view["pregnancy"][1], INFO_TEXT["pregnancy_reminder"])
        self.assertIn("General reminder", view["pregnancy"][2])
        self.assertFalse(view["pregnancy"][3])
        self.assertIn(INFO_TEXT["no_label"], view["notes"])
        self.assertIn("Wikipedia (supplementary", source_line(info, "about_text"))

    def test_candidate_loop_skips_wikipedia_only_name(self):
        router = Router([("Foo_and_bar", (WIKI, True)), ('"BAR"', fda(label(["ORAL"], "Bar label use")))])
        info = self.fetcher(router).fetch("foo/bar")
        self.assertEqual(info["about"], "bar")
        self.assertEqual(info["uses"], "Bar label use")
        self.assertIsNone(info["about_text"])   # the wikipedia page of the first name is not mixed in
        # no other name finds anything: the Wikipedia-only answer is used
        info = self.fetcher(Router([("Baz_and_qux", (WIKI, True))])).fetch("baz/qux")
        self.assertEqual(info["about"], "baz and qux")
        self.assertEqual(info["sources"], {"about_text": "wikipedia"})


class CuratedAndOffline(Base):
    def test_curated_plus_online(self):
        cur = get_curated("paracetamol")
        self.assertTrue(cur)
        info = self.fetcher(Router([(RX, fda(PLR_RX))])).fetch("paracetamol")
        self.assertEqual(info["uses"], cur["uses"])
        self.assertEqual(info["side_effects"], cur["side_effects"])
        self.assertEqual(info["sources"]["uses"], "curated")
        self.assertEqual(info["sources"]["warnings"], "fda")
        raw = json.dumps(self.saved())
        self.assertNotIn(cur["uses"][:30], raw)
        self.assertNotIn('"curated"', raw)

    def test_curated_offline_status(self):
        info = self.fetcher(online=False).fetch("paracetamol")
        self.assertEqual(info["status"], "offline")
        self.assertTrue(info["uses"])
        self.assertIn(INFO_TEXT["offline"], info_view(info, "Paracetamol")["notes"])
        self.assertFalse(os.path.exists(self.path))

    def test_unknown_offline_is_dict_with_status(self):
        info = self.fetcher(online=False).fetch("zzunknown")
        self.assertEqual(info["status"], "offline")
        self.assertEqual(info_view(info, "Zzunknown")["pregnancy"][1], INFO_TEXT["pregnancy_reminder"])

    def test_empty_name(self):
        self.assertIsNone(self.fetcher().fetch(""))


class CacheTests(Base):
    def found(self):
        return Router([(RX, fda(PLR_RX))])

    def test_cache_v3_dates_and_source_line(self):
        f = self.fetcher(self.found())
        info = f.fetch("testdrug")
        entry = self.saved()["testdrug"]
        self.assertEqual(entry["v"], 3)
        self.assertEqual(entry["fetched"], "2026-12-18")
        self.assertEqual(entry["t"], int(T0))
        self.assertEqual(info["fetched"], "2026-12-18")
        line = source_line(info, "uses")
        self.assertIn("retrieved 2026-12-18", line)
        self.assertIn("label dated 2026-01-02", line)
        self.assertIn("label for METFORMIN HYDROCHLORIDE (oral)", line)
        self.assertTrue(line.startswith("Source: US FDA drug label (openFDA)"))
        self.assertEqual(source_line(f.fetch("paracetamol"), "uses"),
                         "Source: " + main.INFO_SOURCES["curated"])   # curated: no label, no date

    def test_second_lookup_uses_cache(self):
        router = self.found()
        f = self.fetcher(router)
        f.fetch("testdrug")
        n = len(router.urls)
        self.assertEqual(f.fetch("testdrug")["uses"], "Foo is indicated for glycemic control")
        self.assertEqual(len(router.urls), n)

    def test_miss_retry_after_7_days(self):
        router = Router()
        f = self.fetcher(router)
        self.assertEqual(f.fetch("zzmiss")["status"], "none")
        self.assertTrue(self.saved()["zzmiss"]["none"])
        n = len(router.urls)
        self.now = T0 + 6 * DAY
        self.assertEqual(f.fetch("zzmiss")["status"], "none")
        self.assertEqual(len(router.urls), n)       # not asked again
        self.now = T0 + 8 * DAY
        f.fetch("zzmiss")
        self.assertGreater(len(router.urls), n)     # asked again
        self.assertIn(INFO_TEXT["none"], info_view(f.fetch("zzmiss"), "Zzmiss")["notes"])

    def test_unreached_not_cached_no_write(self):
        f = self.fetcher(Router(default=(None, False)))
        self.assertEqual(f.fetch("zzdown")["status"], "offline")
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(f.cache, {})

    def test_stale_answer_kept_offline(self):
        self.fetcher(self.found()).fetch("testdrug")
        self.now = T0 + 181 * DAY
        down = self.fetcher(Router(default=(None, False)))
        info = down.fetch("testdrug")
        self.assertEqual(info["status"], "ok")
        self.assertEqual(info["fetched"], "2026-12-18")        # the old date, not today
        self.assertEqual(info["uses"], "Foo is indicated for glycemic control")
        # and an answer 100 days old is still used without asking
        router = Router()
        self.now = T0 + 100 * DAY
        self.fetcher(router).fetch("testdrug")
        self.assertEqual(router.urls, [])

    def test_stale_answer_refreshed_when_online(self):
        self.fetcher(self.found()).fetch("testdrug")
        self.now = T0 + 181 * DAY
        info = self.fetcher(self.found()).fetch("testdrug")
        self.assertEqual(info["fetched"], "2027-06-17")
        self.assertEqual(self.saved()["testdrug"]["fetched"], "2027-06-17")

    def test_retry_flag_on_partial_outage(self):
        f = self.fetcher(Router([(RX, fda(PLR_RX)), ("wikipedia", (None, False))]))
        info = f.fetch("testdrug")
        self.assertTrue(info["retry"])
        self.assertTrue(self.saved()["testdrug"]["retry"])
        router = Router([(RX, fda(PLR_RX))])
        f2 = self.fetcher(router)
        self.now = T0 + 6 * DAY
        f2.fetch("testdrug")
        self.assertEqual(router.urls, [])           # still fresh
        self.now = T0 + 8 * DAY
        f2.fetch("testdrug")
        self.assertTrue(router.urls)                # looked up again
        self.assertNotIn("retry", self.saved()["testdrug"])   # all services answered this time

    def seed(self, count, **extra):
        data = {f"drug{i}": {"v": 3, "t": int(T0) - 1000 + i, "sections": {"uses": "x"}, "sources": {"uses": "fda"}}
                for i in range(count)}
        data.update(extra)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_cache_cap_100(self):
        self.seed(105)
        self.fetcher(self.found()).fetch("testdrug")
        saved = self.saved()
        self.assertEqual(len(saved), 100)
        self.assertIn("testdrug", saved)
        self.assertIn("drug104", saved)         # newest kept
        self.assertNotIn("drug0", saved)        # oldest dropped
        self.assertNotIn("drug5", saved)
        self.assertIn("drug6", saved)

    def test_old_entries_ignored_and_pruned(self):
        self.seed(0, old={"v": 2, "uses": "old text"}, nothing=None, junk={"v": 3, "t": "x"}, lst=[1],
                  miss={"v": 3, "t": int(T0), "none": True})
        router = Router()
        f = self.fetcher(router)
        self.assertEqual(f.fetch("miss")["status"], "none")     # a valid v3 miss: no lookup
        self.assertEqual(router.urls, [])
        self.assertEqual(f.fetch("old")["status"], "none")      # the v2 entry is not used: looked up online
        self.assertTrue(router.urls)
        saved = self.saved()
        self.assertEqual(set(saved), {"miss", "old"})            # invalid entries are gone from the file
        self.assertEqual(saved["old"]["v"], 3)

    def test_cache_whitelist_no_personal_data(self):
        f = self.fetcher(self.found())
        f._store("k", {"v": 3, "t": 1, "sections": {}, "name": "Alice", "phone": "0300", "age": 40})
        self.assertEqual(self.saved()["k"], {"v": 3, "t": 1, "sections": {}})
        f.fetch("testdrug")
        for key, entry in self.saved().items():
            self.assertLessEqual(set(entry), set(CACHE_KEYS), key)
        with open(self.path, encoding="utf-8") as fh:
            self.assertNotIn("Alice", fh.read())

    def test_corrupt_or_list_cache_file(self):
        for text in ("{not json", "[1, 2, 3]", '"text"', ""):
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.write(text)
            f = DrugInfoFetcher(online=False, cache_path=self.path)
            self.assertEqual(f.cache, {}, text)
            self.assertEqual(f.fetch("zzx")["status"], "offline")

    def test_unwritable_location_does_not_break_lookup(self):
        f = DrugInfoFetcher(online=True, cache_path=os.path.join(os.path.dirname(self.path), "no", "such", "c.json"))
        f._get_json = self.found()
        self.assertEqual(f.fetch("testdrug")["status"], "ok")

    def test_no_temp_file_left_behind(self):
        self.fetcher(self.found()).fetch("testdrug")
        self.assertFalse(os.path.exists(self.path + ".tmp"))


class Notes(Base):
    def info(self, route, about="foo", gkey="foo"):
        return {"gkey": gkey, "status": "ok", "about": about, "uses": "Use text", "pregnancy": None,
                "sources": {"uses": "fda"}, "fda": {"name": "FOO", "route": route, "date": ""}, "links": {},
                "fetched": "2026-12-18"}

    def test_route_mismatch_note(self):
        tablet = {"form": "Tablet/Capsule"}
        notes = info_view(self.info("intravenous"), "Foo", tablet)["notes"]
        self.assertIn(INFO_TEXT["route_mismatch"].format(route="intravenous", form="tablet/capsule"), notes)
        self.assertEqual(info_view(self.info("oral"), "Foo", tablet)["notes"], [])
        self.assertEqual(info_view(self.info("intravenous"), "Foo", None)["notes"], [])   # generic search
        self.assertEqual(info_view(self.info("intravenous"), "Foo", {"form": "Other"})["notes"], [])
        self.assertEqual(info_view(self.info("oral"), "Foo", {"form": "Injection"})["notes"],
                         [INFO_TEXT["route_mismatch"].format(route="oral", form="injection")])
        self.assertEqual(info_view(self.info(""), "Foo", tablet)["notes"], [])

    def test_form_route_words_use_real_form_names(self):
        for form in main.FORM_ROUTE_WORDS:
            self.assertIn(form, {name for name, _ in main._FORM_RULES})

    def test_combo_note(self):
        combo = info_view(self.info("oral", about="amoxicillin", gkey="amoxicillin/clavulanate"), "Co-amoxiclav")
        self.assertEqual(combo["notes"], [INFO_TEXT["combo"].format(name="amoxicillin")])
        whole = info_view(self.info("oral", about="amoxicillin and clavulanate", gkey="amoxicillin/clavulanate"),
                          "amoxicillin and clavulanate")
        self.assertEqual(whole["notes"], [])
        other = info_view(self.info("oral", about="acetaminophen", gkey="paracetamol"), "Paracetamol")
        self.assertEqual(other["notes"], [INFO_TEXT["shown_for"].format(name="acetaminophen")])

    def test_safe_links_only(self):
        info = self.info("oral")
        info["links"] = {"fda": "javascript:alert(1)", "medlineplus": "https://medlineplus.gov/druginfo/x.html"}
        self.assertEqual([url for _, url in info_view(info, "Foo")["links"]],
                         ["https://medlineplus.gov/druginfo/x.html"])


class CliOutput(Base):
    def test_print_results_safety_and_sources(self):
        rows = [row("Orig", "Metformin", 100, "10's", "500mg"), row("Cheap", "Metformin", 50, "10's", "500mg"),
                row("Other", "Metformin", 80, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
        self.assertTrue(res["saving"])
        res["drug_info"] = self.fetcher(Router([(RX, fda(PLR_RX)), ("medlineplus", (MEDLINE, True))])).fetch("testdrug")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            print_results(res)
        text = out.getvalue()
        view = info_view(res["drug_info"], res["generic"], res["original"])
        shown = len(view["sections"]) + 1       # the sections and the pregnancy section
        self.assertEqual(sum(1 for line in text.splitlines() if line.strip().startswith("Source:")), shown)
        self.assertIn(SAFETY_NOTE, text)
        self.assertIn("POSSIBLE SAVING", text)
        self.assertIn("Cheapest exact match:", text)
        self.assertNotIn("Switch to", text)
        self.assertNotIn("YOU CAN SAVE", text)
        self.assertNotIn("Always consult" + " your doctor", text)
        self.assertNotIn("Ped text here", text)  # age excerpts are for the apps, not the command line

    def test_safety_note_without_info_or_saving(self):
        rows = [row("Orig", "Metformin", 100, "10's", "500mg")]
        with fixture_finder(rows) as mf:
            res = mf.search("Orig", fetch_info=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            print_results(res)
        self.assertIn(SAFETY_NOTE, out.getvalue())


class AsPoints(Base):
    """main.as_points: drug-info text as points for the web and Android pages; words are never dropped or moved."""

    def test_groups_and_points(self):
        uses = get_curated("metformin")["uses"]
        self.assertEqual(as_points(uses)[0][0], "")
        paracetamol = as_points(get_curated("paracetamol")["side_effects"])
        self.assertIn(("", ["Risk of liver damage with high doses or alcohol use"]), paracetamol)
        self.assertEqual(as_points("Heading:\n- a\n- b"), [("Heading", ["a", "b"])])
        self.assertEqual(as_points("Heading:\n- a\nplain\n- b"), [("Heading", ["a"]), ("", ["plain", "b"])])
        self.assertEqual(as_points("Heading:\nplain one\nplain two"), [("Heading", ["plain one", "plain two"])])
        self.assertEqual(as_points("A:\n- a\nB:\n- b"), [("A", ["a"]), ("B", ["b"])])
        # the plain lines that used to be shown under the heading of the list before them (a safety problem)
        for generic, key, line in (
                ("paracetamol", "side_effects", "Risk of liver damage with high doses or alcohol use"),
                ("amlodipine", "uses", "Reduces risk of stroke and heart attack when used regularly"),
                ("clobetasol propionate", "side_effects", "Avoid: long-term use, face, broken skin."),
                ("gabapentin", "side_effects", "Avoid sudden stop - withdrawal risk"),
                ("sildenafil", "side_effects", "Do NOT use with nitrates (heart medications)"),
                ("escitalopram", "side_effects", "Do not stop suddenly - withdrawal symptoms"),
                ("gliclazide", "side_effects", "Important: regular meals needed to avoid hypoglycemia"),
                ("lactulose", "side_effects", "Generally very safe for long-term use")):
            groups = as_points(get_curated(generic)[key])
            owners = [h for h, pts in groups if line in pts]
            self.assertEqual(owners, [""], (generic, line, groups))

    def test_no_words_dropped_or_reordered(self):
        info = self.fetcher(Router([(RX, fda(PLR_RX)), ("medlineplus", (MEDLINE, True))])).fetch("testdrug")
        fetched = [info[k] for k in ("about_text", "uses", "side_effects", "warnings", "precautions", "pregnancy")
                   if info.get(k)]   # label-shaped answers through the fetcher (no network)
        self.assertTrue(fetched)
        for text in points_corpus() + fetched:
            expected = []
            for ln in (text or "").split("\n"):
                body = main._TRIM_RE.sub("", main._POINT_RE.sub("", ln, count=1))
                if body and body != ":":
                    expected += body.split()
            got = []
            for head, pts in as_points(text):
                got += (head + ":").split() if head else []
                for p in pts:
                    got += p.split()
            self.assertEqual(got, expected, repr(text)[:200])

    def test_limits_and_whitespace(self):
        # the line, with its colon, must be 80 characters or less to be a heading
        self.assertEqual(as_points("x" * 79 + ":")[0][0], "x" * 79)
        self.assertEqual(as_points("x" * 80 + ":"), [("", ["x" * 80 + ":"])])
        emoji = "\U0001F600"
        self.assertEqual(as_points(emoji * 79 + ":")[0][0], emoji * 79)        # code points, not UTF-16 units
        self.assertEqual(as_points(emoji * 80 + ":"), [("", [emoji * 80 + ":"])])
        sentences = "Aaa bbb. Ccc ddd."
        self.assertEqual(as_points(sentences), [("", [sentences])])             # short line: not split
        two = "A" * 100 + ". " + "B" * 100
        self.assertEqual(len(two), 202)
        self.assertEqual(as_points(two), [("", ["A" * 100 + ".", "B" * 100])])
        exactly = "A" * 98 + ". " + "B" * 100
        self.assertEqual(len(exactly), 200)
        self.assertEqual(as_points(exactly), [("", [exactly])])
        lower = "A" * 100 + ". " + "b" * 99                                     # next word not capitalised: no split
        self.assertEqual(as_points(lower), [("", [lower])])
        self.assertEqual(as_points("a\r\n- b\r\n"), [("", ["a", "b"])])
        self.assertEqual(as_points("\u00a0- a\u00a0\n\u2022\u00a0b"), [("", ["a", "b"])])
        self.assertEqual(as_points("\x85- a"), [("", ["\x85- a"])])             # NEL is not white space in JavaScript
        self.assertEqual(as_points("- - nested"), [("", ["- nested"])])        # only one marker is removed
        for empty in (None, "", "\n \n", "- ", ":"):
            self.assertEqual(as_points(empty), [])


class GetJsonLimits(unittest.TestCase):
    """DrugInfoFetcher._get_json with a mocked urlopen (no network): answers over 8 MiB are not read or used."""

    class Resp:
        def __init__(self, data):
            self.data, self.asked = data, []

        def read(self, n=-1):
            self.asked.append(n)
            return self.data if n is None or n < 0 else self.data[:n]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def get(self, data=None, error=None):
        resp = self.Resp(data)
        with mock.patch("urllib.request.urlopen", side_effect=error, return_value=resp) as urlopen:
            out = DrugInfoFetcher._get_json("https://api.fda.gov/drug/label.json?x=1")
        self.assertEqual(urlopen.call_count, 1)
        return out, resp

    def test_small_answer(self):
        out, resp = self.get(b'{"results": [1, 2]}')
        self.assertEqual(out, ({"results": [1, 2]}, True))
        self.assertEqual(resp.asked, [DrugInfoFetcher.MAX_RESPONSE + 1])   # never reads more than the limit + 1

    def test_answer_over_the_limit_is_no_answer(self):
        big = b'"' + b"a" * DrugInfoFetcher.MAX_RESPONSE + b'"'            # valid JSON, but 8 MiB + 2 bytes
        out, _ = self.get(big)
        self.assertEqual(out, (None, False))

    def test_answer_exactly_at_the_limit_is_used(self):
        body = b'"' + b"a" * (DrugInfoFetcher.MAX_RESPONSE - 2) + b'"'
        out, _ = self.get(body)
        self.assertEqual(out[1], True)
        self.assertEqual(len(out[0]), DrugInfoFetcher.MAX_RESPONSE - 2)

    def test_http_errors_and_bad_json(self):
        def http(code):
            return urllib.error.HTTPError("https://x", code, "err", {}, None)
        self.assertEqual(self.get(error=http(404))[0], (None, True))      # the service answered: nothing found
        self.assertEqual(self.get(error=http(500))[0], (None, False))
        self.assertEqual(self.get(b"<html>not json</html>")[0], (None, False))
        self.assertEqual(self.get(b"\xff\xfe")[0], (None, False))
        self.assertEqual(self.get(error=OSError("offline"))[0], (None, False))


if __name__ == "__main__":
    unittest.main()
