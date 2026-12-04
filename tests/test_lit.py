"""Tests of the literature tools (gs/lit.py, gs/fetch.py, gs/cite.py), offline.

The network is replaced by FakeNet, which serves the recorded responses in tests/fixtures/lit/ by URL pattern. The
fixtures describe a small consistent world: paper A (arXiv 2301.00001, DOI 10.1234/cpup.2023, on Semantic Scholar,
OpenAlex and arXiv), paper B (arXiv 2205.12345, Semantic Scholar and arXiv) and paper C (arXiv only).
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PLUGIN)

from gs import cite, cli, fetch, lit, lit_http  # noqa: E402

FIX = os.path.join(PLUGIN, "tests", "fixtures", "lit")
PDF_BYTES = b"%PDF-1.4\n% a tiny stand-in for a PDF\n"

# (regex over the full URL, fixture file | bytes | HTTP status). The first match wins.
ROUTES = [
    (r"^https://api\.semanticscholar\.org/graph/v1/paper/search/bulk\?", "s2_bulk.json"),
    (r"^https://api\.semanticscholar\.org/graph/v1/paper/search/match\?", 404),
    (r"^https://api\.semanticscholar\.org/graph/v1/paper/(ARXIV:2301\.00001|DOI:10\.1234|a{40})", "s2_paper_a.json"),
    (r"^https://api\.semanticscholar\.org/", 404),
    (r"^https://api\.openalex\.org/works/doi:10\.48550", 404),
    (r"^https://api\.openalex\.org/works/(doi:10\.1234/cpup\.2023|W111)\?", "openalex_work_a.json"),
    (r"^https://api\.openalex\.org/works\?", "openalex_works.json"),
    (r"^https://export\.arxiv\.org/api/query\?.*id_list=2301\.00001", "arxiv_a.xml"),
    (r"^https://export\.arxiv\.org/api/query\?.*search_query=.*[?&]start=[1-9]", "arxiv_empty.xml"),  # page 2
    (r"^https://export\.arxiv\.org/api/query\?.*search_query=", "arxiv_search.xml"),
    (r"^https://doi\.org/10\.1234/cpup\.2023", "doi_csl_a.json"),
    (r"^https://arxiv\.org/html/2301\.00001v1$", "arxiv_a.html"),
    (r"^https://arxiv\.org/pdf/2301\.00001v1$", PDF_BYTES),
]


class FakeNet:
    """Stands in for lit_http.opener: serves fixtures, records every request, and can fail chosen hosts."""

    def __init__(self, routes=ROUTES, fail=()):
        self.routes, self.fail, self.calls = routes, tuple(fail), []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers)))
        if any(f in url for f in self.fail):
            raise urllib.error.HTTPError(url, 400, "bad request (simulated)", {}, None)
        for rx, target in self.routes:
            if re.search(rx, url):
                if callable(target):  # computes the answer (or raises), e.g. a 429 before success
                    target = target(url)
                if isinstance(target, (dict, list)):
                    return json.dumps(target).encode(), "application/json"
                if isinstance(target, str) and target.lstrip().startswith("<"):
                    return target.encode(), "application/atom+xml"
                if isinstance(target, int):
                    raise urllib.error.HTTPError(url, target, "simulated", {}, None)
                if isinstance(target, bytes):
                    return target, "application/pdf"
                with open(os.path.join(FIX, target), "rb") as f:
                    body = f.read()
                return body, "text/html" if target.endswith(".html") else "application/json"
        raise urllib.error.HTTPError(url, 404, "no fixture for this URL", {}, None)


class NetCase(unittest.TestCase):
    """Patches the opener, turns pacing off and clears the API environment for every test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gs-lit-")
        self.net = FakeNet()
        self.patches = [mock.patch.object(lit_http, "opener", self.net), mock.patch.object(lit_http, "PACING", False),
                        mock.patch.dict(os.environ, {}, clear=False)]
        for p in self.patches:
            p.start()
        for k in ("S2_API_KEY", "OPENALEX_MAILTO", "RESEARCHRSI_MAILTO", "LABCREW_MAILTO"):
            os.environ.pop(k, None)
        lit_http.reset()
        cite._CSL.clear()  # doi.org answers are cached per process; each test has its own world
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        for p in reversed(self.patches):
            p.stop()
        lit_http.reset()
        cite.load_pack_venues(None, os.path.join(self.tmp, "no-session"))
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gs(self, *argv):
        """Run `gs ...` in-process: (exit code, stdout)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
                err.write(str(e.code))
        self.last_err = err.getvalue()
        return code, out.getvalue()


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def read_text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def read_jsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


class TestSearch(NetCase):
    def test_search_all_sources_writes_records_and_run_log(self):
        out = os.path.join(self.tmp, "runs", "01-exact.jsonl")
        code, _ = self.gs("lit", "search", "--block", "conformal prediction", "--block", "portfolio", "--out", out)
        self.assertEqual(code, 0, self.last_err)
        recs = read_jsonl(out)
        self.assertEqual(len(recs), 5)  # 2 from S2, 1 from OpenAlex, 2 from arXiv
        self.assertEqual({r["sources"] for r in recs}, {"s2", "openalex", "arxiv"})
        run = load_json(os.path.splitext(out)[0] + ".run.json")
        self.assertEqual(run["command"], "search")
        self.assertEqual([e["status"] for e in run["sources"]], ["ok", "ok", "ok"])
        self.assertEqual(run["args"]["block"], ["conformal prediction", "portfolio"])
        self.assertIn("UNRANKED", run["sources"][1]["mode"])  # no S2 key: bulk search, not relevance-ranked
        self.assertFalse(run["s2_api_key_set"])

    def test_neutral_user_agent_and_no_contact_without_env(self):
        self.gs("lit", "search", "--block", "conformal", "--out", os.path.join(self.tmp, "a.jsonl"))
        self.assertTrue(self.net.calls)
        for url, headers in self.net.calls:
            self.assertEqual(headers["User-Agent"], "researchrsi/0.1")
            self.assertNotIn("x-api-key", headers)
            self.assertNotIn("mailto", url)

    def test_researchrsi_mailto_is_the_contact_variable(self):
        for var in ("RESEARCHRSI_MAILTO", "LABCREW_MAILTO"):          # LABCREW_MAILTO: the older name
            with self.subTest(var):
                self.net.calls.clear()
                os.environ.pop("RESEARCHRSI_MAILTO", None)
                os.environ[var] = "contact-from-env"
                self.gs("lit", "search", "--block", "conformal", "--source", "openalex", "--out",
                        os.path.join(self.tmp, var + ".jsonl"))
                oa = [u for u, _ in self.net.calls if "openalex" in u]
                self.assertTrue(oa and all("mailto=contact-from-env" in u for u in oa))

    def test_contact_and_key_only_from_env(self):
        os.environ["OPENALEX_MAILTO"] = "contact-from-env"
        os.environ["S2_API_KEY"] = "k-123"
        self.gs("lit", "search", "--block", "conformal", "--source", "openalex,s2",
                "--sort", "citations", "--out", os.path.join(self.tmp, "a.jsonl"))
        oa = [u for u, _ in self.net.calls if "openalex" in u]
        s2 = [h for u, h in self.net.calls if "semanticscholar" in u]
        self.assertTrue(oa and all("mailto=contact-from-env" in u for u in oa))
        self.assertTrue(s2 and all(h.get("x-api-key") == "k-123" for h in s2))

    def test_one_failing_source_gives_partial_exit_code(self):
        self.net.fail = ("export.arxiv.org",)
        out = os.path.join(self.tmp, "b.jsonl")
        code, _ = self.gs("lit", "search", "--block", "conformal", "--out", out)
        self.assertEqual(code, 2)
        run = load_json(os.path.splitext(out)[0] + ".run.json")
        self.assertEqual({e["source"]: e["status"] for e in run["sources"]}["arxiv"], "failed")
        self.assertEqual(len(read_jsonl(out)), 3)

    def test_query_with_several_sources_is_refused(self):
        with self.assertRaises(lit.LitError):
            lit.search_records(query="x", source="all")
        code, _ = self.gs("lit", "search", "--query", "x", "--out", os.path.join(self.tmp, "c.jsonl"))
        self.assertEqual(code, 1)

    def test_merge_dedups_across_sources_and_recall(self):
        out = os.path.join(self.tmp, "r", "01.jsonl")
        self.gs("lit", "search", "--block", "conformal", "--out", out)
        code, _ = self.gs("lit", "merge", out, "--out", os.path.join(self.tmp, "r", "records.csv"))
        self.assertEqual(code, 0)
        merged = read_jsonl(os.path.join(self.tmp, "r", "records.jsonl"))
        self.assertEqual(sorted(r["title"] for r in merged),
                         ["Conformal Prediction with Universal Portfolios",
                          "Online Conformal Inference under Distribution Shift",
                          "Portfolio Theory for Prediction Sets"])
        a = next(r for r in merged if r["doi"] == "10.1234/cpup.2023")
        self.assertEqual(a["sources"], "openalex;s2")
        seeds = os.path.join(self.tmp, "seeds.txt")
        with open(seeds, "w") as f:
            f.write("# seeds\n2205.12345\nA Paper Nobody Wrote About Anything\n")
        code, text = self.gs("lit", "recall", "--records", os.path.join(self.tmp, "r", "records.csv"), "--seeds", seeds)
        self.assertIn("seed recovery by search/chase: 1/2", text)


class TestLookup(NetCase):
    def test_arxiv_id_is_verified_and_merged(self):
        code, text = self.gs("lit", "lookup", "arXiv:2301.00001")
        self.assertEqual(code, 0, self.last_err)
        line = json.loads(text.splitlines()[0])
        self.assertTrue(line["verified"])
        self.assertEqual(line["match"]["doi"], "10.1234/cpup.2023")
        self.assertEqual(line["match"]["openalex"], "W111")

    def test_unknown_title_is_not_verified(self):
        code, text = self.gs("lit", "lookup", "A Paper Nobody Wrote About Anything")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(text)["verified"])

    def test_identifier_kinds(self):
        self.assertEqual(lit.id_kind("https://doi.org/10.1234/X"), ("doi", "10.1234/x"))
        self.assertEqual(lit.id_kind("arXiv:2301.00001v3"), ("arxiv", "2301.00001"))
        self.assertEqual(lit.id_kind("W111"), ("openalex", "W111"))
        self.assertEqual(lit.id_kind("Some title"), ("title", "Some title"))
        self.assertEqual(lit.record(doi="10.48550/arXiv.2301.00001")["key"], "arxiv:2301.00001")


class TestFetch(NetCase):
    def test_arxiv_paper_html_and_pdf_without_pdf_tools(self):
        # Neither pdftotext nor pypdf: the PDF is still saved and a clear warning says how to get its text.
        with mock.patch.object(fetch.shutil, "which", return_value=None), mock.patch.dict(sys.modules, {"pypdf": None}):
            code, text = self.gs("fetch", "2301.00001", "--dir", os.path.join(self.tmp, "papers"))
        self.assertEqual(code, 0, self.last_err)
        summary = json.loads(text)
        self.assertTrue(summary["verified"])
        self.assertEqual(sorted(summary["files"]), ["paper.md", "paper.pdf"])
        self.assertIn(fetch.PDF_TOOL_HINT, summary["warnings"])
        folder = summary["folder"]
        self.assertTrue(folder.endswith("lovelace2023conformal"))
        md = read_text(os.path.join(folder, "paper.md"))
        self.assertIn("## 2. Method", md)
        self.assertIn("$\\alpha_t$", md)
        self.assertIn("| Ours | 0.90 |", md)
        self.assertNotIn("skip me", md)
        meta = load_json(os.path.join(folder, "meta.json"))
        self.assertEqual(meta["arxiv_version_read"], 1)
        self.assertGreaterEqual(len(meta["outline"]), 5)

    def test_identify(self):
        self.assertEqual(fetch.identify("https://arxiv.org/abs/2301.00001v2"), ("arxiv", "2301.00001v2"))
        self.assertEqual(fetch.identify("doi:10.1234/ABC"), ("doi", "10.1234/abc"))
        self.assertEqual(fetch.identify("https://openreview.net/forum?id=abc-1"), ("openreview", "abc-1"))
        self.assertEqual(fetch.identify("A title"), ("title", "A title"))


BIB = r"""@string{icml = "International Conference on Machine Learning"}
% @article{commented, title={Not cited}}
@article{lovelace2023,
  title = {Conformal Prediction with Universal Portfolios},
  author = {Lovelace, Ada and Turing, Alan},
  journal = {arXiv preprint arXiv:2301.00001},
  eprint = {2301.00001},
  archivePrefix = {arXiv},
  year = {2023}
}
@inproceedings{other,
  title = {Something {MICCAI} Related},
  author = {Hopper, Grace},
  booktitle = icml,
  year = 2021
}
"""


class TestCite(NetCase):
    def write(self, name, text):
        p = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_parse_bib_strings_comments_and_fields(self):
        es = cite.parse_bib(BIB)
        self.assertEqual([e["key"] for e in es], ["lovelace2023", "other"])
        ref = cite.ref_from_bib(es[0])
        self.assertEqual(ref["arxiv"], "2301.00001")
        self.assertEqual(cite.ref_from_bib(es[1])["venue"], "International Conference on Machine Learning")

    def test_texcheck_missing_and_unused_keys(self):
        self.write("refs.bib", BIB)
        tex = self.write("main.tex", "\\documentclass{article}\\begin{document}\nWe build on \\cite{lovelace2023, ghost}."
                                     "\n\\bibliography{refs}\n\\end{document}\n")
        code, text = self.gs("cite", "texcheck", tex)
        self.assertEqual(code, 1)
        res = json.loads(text)
        self.assertEqual(res["missing_in_bib"], ["ghost"])
        self.assertEqual(res["unused_in_bib"], ["other"])

    def test_pack_venues_are_data_not_built_in(self):
        cite.load_pack_venues(None, os.path.join(self.tmp, "no-session"))
        self.assertEqual(cite.venue_tags("MICCAI 2024"), set())
        self.assertEqual(cite.venue_tags("Proceedings of ICML"), {"ICML"})
        cite.load_pack_venues("medai")
        self.assertEqual(cite.venue_tags("MICCAI 2024"), {"MICCAI"})
        self.assertIn("TMI", cite.JOURNALS)
        cite.load_pack_venues(None, os.path.join(self.tmp, "no-session"))
        self.assertNotIn("TMI", cite.JOURNALS)

    def test_pack_is_read_from_the_session(self):
        os.makedirs(os.path.join(self.tmp, ".researchrsi"))
        with open(os.path.join(self.tmp, ".researchrsi", "config.json"), "w") as f:
            json.dump({"pack": {"name": "medai", "dir": os.path.join(PLUGIN, "packs", "medai")}}, f)
        cite.load_pack_venues(None, None)
        self.assertEqual(cite.venue_tags("Medical Image Analysis"), {"MedIA"})

    def test_verify_preprint_that_was_published(self):
        bib = self.write("refs.bib", BIB.split("@inproceedings")[0])
        out = os.path.join(self.tmp, "cc", "report.jsonl")
        code, _ = self.gs("cite", "verify", bib, "--out", out)
        self.assertEqual(code, 0, self.last_err)
        rep = read_jsonl(out)
        self.assertEqual(len(rep), 1)
        codes = {i["code"] for i in rep[0]["issues"]}
        self.assertEqual(rep[0]["status"], "fix")
        self.assertIn("PUBLISHED_VERSION", codes)
        self.assertEqual(rep[0]["match"]["doi"], "10.1234/cpup.2023")
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "cc", "report.md")))
        self.assertIsNotNone(lit_http.RATE_BUDGET)  # verify waits out rate limits within a budget


# ---------------------------------------------------------------- versions, placeholders and rate limits

def arxiv_feed(aid, title, published, authors, journal_ref=""):
    jr = f"<arxiv:journal_ref>{journal_ref}</arxiv:journal_ref>" if journal_ref else ""
    names = "".join(f"<author><name>{a}</name></author>" for a in authors)
    return (f'<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom" '
            f'xmlns:arxiv="http://arxiv.org/schemas/atom"><entry><id>http://arxiv.org/abs/{aid}v4</id>'
            f"<published>{published}T00:00:00Z</published><title>{title}</title><summary>A toolkit.</summary>"
            f"{names}{jr}</entry></feed>")


SK_TITLE = "Scikit-learn: Machine Learning in Python"
SK_ARXIV_AUTHORS = ["Fabian Pedregosa", "Gael Varoquaux", "Alexandre Gramfort", "Gilles Louppe"]


def oa_work(source, source_type="repository", wid="W900", year=2012, authors=SK_ARXIV_AUTHORS, title=SK_TITLE):
    loc = {"source": {"display_name": source, "type": source_type} if source else None,
           "landing_page_url": "https://example.org/handle/1"}
    return {"id": f"https://openalex.org/{wid}", "doi": None, "display_name": title, "publication_year": year,
            "publication_date": f"{year}-01-02", "cited_by_count": 100, "is_retracted": False,
            "ids": {"openalex": f"https://openalex.org/{wid}"}, "primary_location": loc, "locations": [loc],
            "authorships": [{"author": {"display_name": a}} for a in authors], "type": "article"}


def dblp_hits(*infos):
    return {"result": {"hits": {"@total": str(len(infos)), "hit": [{"info": i} for i in infos]}}}


DBLP_JMLR = {"title": "Scikit-learn: Machine Learning in Python.", "venue": "J. Mach. Learn. Res.", "year": "2011",
             "type": "Journal Articles", "authors": {"author": [{"text": "Fabian Pedregosa"},
                                                                {"text": "Gael Varoquaux 0001"},
                                                                {"text": "Alexandre Gramfort"}]}}
DBLP_CORR = {"title": "Scikit-learn: Machine Learning in Python.", "venue": "CoRR", "year": "2012",
             "type": "Informal and Other Publications", "authors": {"author": [{"text": "Fabian Pedregosa"}]}}


def sk_routes(oa=None, journal_ref="", dblp=None, extra=(), arxiv_authors=SK_ARXIV_AUTHORS, searchable=False):
    """A scikit-learn-like world: arXiv 1201.0490 (2012, 4 authors), a repository copy in OpenAlex, and (optionally)
    a JMLR 2011 version with 3 authors and no DOI. searchable: arXiv title search finds the preprint."""
    oa = oa if oa is not None else oa_work("ORBi (University of Liège)")
    feed = arxiv_feed("1201.0490", SK_TITLE, "2012-01-02", arxiv_authors, journal_ref)
    return list(extra) + [
        (r"^https://export\.arxiv\.org/api/query\?.*id_list=1201\.0490", feed),
        (r"^https://export\.arxiv\.org/api/query\?",
         feed if searchable else arxiv_feed("9999.99999", "Unrelated", "2020-01-01", ["X Y"])),
        (r"^https://api\.semanticscholar\.org/", 404),
        (r"^https://api\.openalex\.org/works/doi:10\.48550/arxiv\.1201\.0490", oa),
        (r"^https://api\.openalex\.org/works/W900", oa),
        (r"^https://api\.openalex\.org/works\?", {"results": [oa]}),
        (r"^https://dblp\.org/search/publ/api\?", dblp if dblp is not None else 404),
    ]


SK_PREPRINT = r"""@article{pedregosa2011scikit,
  title = {Scikit-learn: Machine Learning in {P}ython},
  author = {Pedregosa, Fabian and Varoquaux, Ga{\"e}l and Gramfort, Alexandre and Louppe, Gilles},
  journal = {arXiv preprint arXiv:1201.0490},
  year = {2012},
  eprint = {1201.0490},
  archivePrefix = {arXiv}
}
"""
SK_JMLR = r"""@article{pedregosa2011scikit,
  title = {Scikit-learn: Machine Learning in {P}ython},
  author = {AUTHORS},
  journal = {Journal of Machine Learning Research},
  volume = {12},
  pages = {2825--2830},
  year = {YEAR}EXTRA
}
"""


def sk_jmlr(authors="Pedregosa, Fabian and Varoquaux, Ga{\\\"e}l and Gramfort, Alexandre", year="2011", extra=""):
    return SK_JMLR.replace("AUTHORS", authors).replace("YEAR", year).replace("EXTRA", extra)


class TestCiteVersions(NetCase):
    """Repository copies, venue versions without a DOI and ACM placeholder DOIs (false failures seen in a real
    audit), and the strict cases that must keep failing."""

    def verify(self, bib_text, routes):
        self.net.routes = routes
        bib = os.path.join(self.tmp, "refs.bib")
        with open(bib, "w", encoding="utf-8") as f:
            f.write(bib_text)
        out = os.path.join(self.tmp, "cc", "report.jsonl")
        code, _ = self.gs("cite", "verify", bib, "--out", out, "--refresh")
        rep = read_jsonl(out)
        self.assertEqual(len(rep), 1)
        return code, rep[0], {i["code"]: i for i in rep[0]["issues"]}

    def test_repository_copy_is_not_a_published_version(self):
        for name, stype in (("ORBi (University of Liège)", "repository"), ("TU/e Research Portal", None)):
            _, r, codes = self.verify(SK_PREPRINT, sk_routes(oa=oa_work(name, stype)))
            self.assertEqual(r["status"], "ok", r["issues"])
            self.assertNotIn("PUBLISHED_VERSION", codes)
            self.assertNotIn(name, r["match"]["venue"])

    def test_venue_without_doi_cited_as_published_verifies(self):
        # JMLR 2011 with 3 authors; the arXiv/OpenAlex records say 2012 with 4 authors.
        code, r, codes = self.verify(sk_jmlr(), sk_routes(dblp=dblp_hits(DBLP_JMLR, DBLP_CORR)))
        self.assertEqual(code, 0, r["issues"])
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertFalse({"YEAR_MISMATCH", "AUTHOR_COUNT", "AUTHOR_NAMES", "VERSION_MISMATCH"} & set(codes))
        self.assertEqual(r["match"]["pub_year"], "2011")

    def test_venue_version_tolerates_and_others(self):
        _, r, codes = self.verify(sk_jmlr(authors="Pedregosa, Fabian and others"),
                                  sk_routes(dblp=dblp_hits(DBLP_JMLR)))
        self.assertEqual(r["status"], "ok", r["issues"])

    def test_preprint_of_a_venue_version_without_doi_passes(self):
        routes = sk_routes(journal_ref="Journal of Machine Learning Research (2011)", dblp=dblp_hits(DBLP_JMLR))
        code, r, codes = self.verify(SK_PREPRINT, routes)
        self.assertEqual(code, 0, r["issues"])
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertNotIn("PUBLISHED_VERSION", codes)
        self.assertEqual(codes["PUBLISHED_VERSION_NO_DOI"]["severity"], "info")
        self.assertNotIn("AUTHOR_COUNT", codes)  # the arXiv version's 4 authors, as cited

    def test_acm_placeholder_doi_is_no_doi(self):
        title = "On Over-fitting in Model Selection and Subsequent Selection Bias in Performance Evaluation"
        s2 = {"paperId": "f" * 40, "title": title, "year": 2010, "venue": "Journal of machine learning research",
              "publicationVenue": {"name": "Journal of machine learning research"},
              "journal": {"name": "J. Mach. Learn. Res."}, "publicationTypes": ["JournalArticle"],
              "publicationDate": "2010-03-01", "authors": [{"name": "G. Cawley"}, {"name": "N. Talbot"}],
              "externalIds": {"DOI": "10.5555/1756006.1859921"}, "url": "https://www.semanticscholar.org/paper/f"}
        bib = r"""@article{cawley2010overfitting,
  title = {On Over-fitting in Model Selection and Subsequent Selection Bias in Performance Evaluation},
  author = {Cawley, Gavin C. and Talbot, Nicola L. C.},
  journal = {Journal of Machine Learning Research},
  volume = {11},
  year = {2010},
  doi = {10.5555/1756006.1859921}
}
"""
        routes = [(r"^https://api\.semanticscholar\.org/graph/v1/paper/search/match", {"data": [s2]}),
                  (r"^https://api\.semanticscholar\.org/graph/v1/paper/f{40}", s2),
                  (r"^https://doi\.org/10\.5555", 404)] + ROUTES
        code, r, codes = self.verify(bib, routes)
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertFalse({"DOI_REJECTED", "BAD_DOI", "DOI_DIFFERENT"} & set(codes))
        self.assertFalse([u for u, _ in self.net.calls if "doi.org/10.5555" in u or "10.5555" in u])
        self.assertEqual(cite.ref_from_bib(cite.parse_bib(bib)[0])["doi"], "")

    def test_dblp_browser_check_is_a_note_not_a_failure(self):
        wall = lambda url: "<!doctype html><title>Making sure you're not a bot!</title>"  # noqa: E731
        routes = sk_routes(journal_ref="Journal of Machine Learning Research (2011)")
        routes[routes.index((r"^https://dblp\.org/search/publ/api\?", 404))] = (r"^https://dblp\.org/", wall)
        four = "Pedregosa, Fabian and Varoquaux, Gael and Gramfort, Alexandre and Louppe, Gilles"
        _, r, codes = self.verify(sk_jmlr(authors=four, extra=",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"),
                                  routes)
        self.assertEqual(r["status"], "ok", r["issues"])  # the arXiv journal reference dates the JMLR version
        self.assertEqual(codes["CHECK_SKIPPED"]["severity"], "info")
        self.assertEqual(len([u for u, _ in self.net.calls if "dblp.org" in u]), 1)

    def test_versions_with_different_author_lists(self):
        # arXiv lists 5 authors, OpenAlex 4; the citation names 4 that all appear in a version.
        five = SK_ARXIV_AUTHORS + ["Vincent Dubourg"]
        cited = "Pedregosa, Fabian and Varoquaux, Gael and Gramfort, Alexandre and Dubourg, Vincent"
        eprint = ",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"
        routes = sk_routes(journal_ref="Journal of Machine Learning Research (2011)", arxiv_authors=five)
        _, r, codes = self.verify(sk_jmlr(authors=cited, extra=eprint), routes)
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertIn("AUTHORS_VARY", codes)
        # A name that no version lists is still reported.
        _, r, codes = self.verify(sk_jmlr(authors=cited.replace("Dubourg", "Fakename"), extra=eprint), routes)
        self.assertEqual(r["status"], "fix")
        self.assertIn("AUTHOR_NAMES", codes)

    def test_venue_version_of_unknown_length(self):
        # The JMLR version is known only from the arXiv journal reference (no author list); the citation names 3 of
        # the arXiv version's 4 authors. A name no version lists is still reported.
        eprint = ",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"
        routes = sk_routes(journal_ref="Journal of Machine Learning Research (2011)")
        _, r, codes = self.verify(sk_jmlr(extra=eprint), routes)
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertIn("AUTHORS_VARY", codes)
        _, r, codes = self.verify(sk_jmlr(authors="Pedregosa, Fabian and Varoquaux, Gael and Fakename, Ann",
                                          extra=eprint), routes)
        self.assertNotEqual(r["status"], "ok")
        self.assertIn("AUTHOR_NAMES", codes)

    def test_arxiv_journal_reference_found_by_title(self):
        # Found by title in OpenAlex only (no DOI, no arXiv id, Semantic Scholar and DBLP silent): the arXiv record
        # of the same work dates the JMLR version.
        four = "Pedregosa, Fabian and Varoquaux, Gael and Gramfort, Alexandre and Louppe, Gilles"
        routes = sk_routes(journal_ref="Journal of Machine Learning Research (2011)", searchable=True)
        _, r, codes = self.verify(sk_jmlr(authors=four), routes)
        self.assertEqual(r["status"], "ok", r["issues"])

    def test_journal_year_unconfirmed_while_venue_sources_are_out(self):
        # DBLP did not answer and no source lists the JMLR version: a journal year two years after the preprint
        # cannot be judged (it is not called wrong); one far from every known date still is.
        wall = lambda url: "<!doctype html><title>Making sure you're not a bot!</title>"  # noqa: E731
        routes = sk_routes()
        routes[routes.index((r"^https://dblp\.org/search/publ/api\?", 404))] = (r"^https://dblp\.org/", wall)
        four = "Pedregosa, Fabian and Varoquaux, Gael and Gramfort, Alexandre and Louppe, Gilles"
        eprint = ",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"
        _, r, codes = self.verify(sk_jmlr(authors=four, year="2014", extra=eprint), routes)
        self.assertEqual(r["status"], "ok", r["issues"])
        self.assertIn("YEAR_UNCONFIRMED", codes)
        _, r, codes = self.verify(sk_jmlr(authors=four, year="2019", extra=eprint), routes)
        self.assertEqual(codes["YEAR_MISMATCH"]["severity"], "warn")

    def test_registry_author_entry_holding_several_names(self):
        # Dataset registries (UCI through DataCite, then OpenAlex) can store all creators as one author.
        w = oa_work("UCI Machine Learning Repository", "repository", authors=["Ron Cole, Mark Fanty"], title="ISOLET")
        self.assertEqual(lit.from_oa(w, "test")["authors"], "Ron Cole; Mark Fanty")
        self.assertEqual(lit.split_joined("Cole, Ron"), ["Cole, Ron"])
        self.assertEqual(lit.split_joined("van der Berg, Jan"), ["van der Berg, Jan"])

    # --- strict cases stay strict

    def test_wrong_year_for_every_version_still_fails(self):
        _, r, codes = self.verify(sk_jmlr(year="2015", extra=",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"),
                                  sk_routes(dblp=dblp_hits(DBLP_JMLR)))
        self.assertNotEqual(r["status"], "ok")
        self.assertEqual(codes["YEAR_MISMATCH"]["severity"], "warn")

    def test_wrong_authors_still_fail(self):
        code, r, codes = self.verify(sk_jmlr(authors="Smith, John and Jones, Mary and Brown, Ann"),
                                     sk_routes(dblp=dblp_hits(DBLP_JMLR)))
        self.assertEqual(code, 1)
        self.assertEqual(r["status"], "error")

    def test_wrong_authors_with_identifier_still_fail(self):
        _, r, codes = self.verify(sk_jmlr(authors="Smith, John and Jones, Mary and Brown, Ann",
                                          extra=",\n  eprint = {1201.0490},\n  archivePrefix = {arXiv}"),
                                  sk_routes(dblp=dblp_hits(DBLP_JMLR)))
        self.assertEqual(r["status"], "error")
        self.assertIn("FIRST_AUTHOR_MISMATCH", codes)

    def test_hallucinated_title_still_fails(self):
        bib = sk_jmlr().replace("Scikit-learn: Machine Learning in {P}ython",
                                "Quantum Gradient Folding for Self-Healing Tabular Learners")
        code, r, codes = self.verify(bib, sk_routes(dblp=dblp_hits(DBLP_JMLR)))
        self.assertEqual(code, 1)
        self.assertIn("NOT_FOUND", codes)

    def test_doi_of_another_paper_still_fails(self):
        csl ={"title": "A Completely Different Paper About Cats", "type": "journal-article",
               "issued": {"date-parts": [[2023]]}, "container-title": "Cat Journal"}
        routes = [(r"^https://doi\.org/10\.1234/cpup\.2023", csl)] + ROUTES
        _, r, codes = self.verify(BIB.split("@inproceedings")[0].replace(
            "journal = {arXiv preprint arXiv:2301.00001},\n  eprint = {2301.00001},\n  archivePrefix = {arXiv},\n",
            "journal = {ICML},\n  doi = {10.1234/cpup.2023},\n"), routes)
        self.assertEqual(r["status"], "error")
        self.assertIn("BAD_DOI", codes)


class TestRateLimits(NetCase):
    """429 answers are waited out (Retry-After, backoff, slower pacing) within a per-run budget."""

    def flaky(self, n_429, retry_after="7", then="openalex_work_a.json"):
        state = {"n": 0}

        def answer(url):
            state["n"] += 1
            if state["n"] <= n_429:
                raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": retry_after}, None)
            with open(os.path.join(FIX, then), "rb") as f:
                return json.loads(f.read())
        return answer, state

    def test_retry_after_is_honored_and_counted(self):
        answer, state = self.flaky(2)
        self.net.routes = [(r"^https://api\.openalex\.org/works/W111", answer)] + ROUTES
        lit_http.set_rate_budget(300, 180)
        w = lit.oa_get("/works/W111", {})
        self.assertEqual(w["display_name"], "Conformal Prediction with Universal Portfolios")
        self.assertEqual(state["n"], 3)
        self.assertEqual(lit_http._waited["api.openalex.org"], 14.0)  # 2 x Retry-After 7 s
        self.assertGreaterEqual(lit_http._gap["api.openalex.org"], 1.0)  # paced more slowly afterwards

    def test_retry_after_http_date_and_cap(self):
        err = urllib.error.HTTPError("u", 429, "x", {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, None)
        self.assertEqual(lit_http.retry_after(err), 0.0)  # a date in the past: retry now
        answer, _ = self.flaky(1, retry_after="3600")
        self.net.routes = [(r"^https://api\.openalex\.org/works/W111", answer)] + ROUTES
        lit_http.set_rate_budget(300, 180)
        lit.oa_get("/works/W111", {})
        self.assertEqual(lit_http._waited["api.openalex.org"], lit_http.MAX_WAIT)

    def test_budget_exhausted_raises_rate_limited(self):
        answer, state = self.flaky(10 ** 6, retry_after="60")
        self.net.routes = [(r"^https://api\.openalex\.org/", answer)] + ROUTES
        lit_http.set_rate_budget(300, 180)
        with self.assertRaises(lit_http.RateLimited):
            lit.oa_get("/works/W111", {})
        self.assertEqual(state["n"], 4)  # three 60 s waits fill the 180 s share, the fourth 429 gives up
        n = state["n"]
        with self.assertRaises(lit_http.RateLimited):
            lit.oa_get("/works/W111", {})
        self.assertEqual(state["n"], n + 1)  # budget spent: one try, no more waiting

    def test_verify_waits_out_429_instead_of_skipping(self):
        oa, _ = self.flaky(3)
        s2, _ = self.flaky(3, then="s2_paper_a.json")
        self.net.routes = [(r"^https://api\.openalex\.org/works/(doi:10\.1234/cpup\.2023|W111)\?", oa),
                           (r"^https://api\.semanticscholar\.org/graph/v1/paper/ARXIV:2301\.00001", s2)] + ROUTES
        bib = os.path.join(self.tmp, "refs.bib")
        with open(bib, "w", encoding="utf-8") as f:
            f.write(BIB.split("@inproceedings")[0])
        out = os.path.join(self.tmp, "cc", "report.jsonl")
        self.gs("cite", "verify", bib, "--out", out)
        r = read_jsonl(out)[0]
        codes = {i["code"] for i in r["issues"]}
        self.assertFalse({"LOOKUP_FAILED", "CHECK_SKIPPED"} & codes, r["issues"])
        self.assertEqual(r["match"]["s2_id"], "a" * 40)

    def test_verify_reports_lookup_failed_only_after_retries(self):
        always, state = self.flaky(10 ** 6, retry_after="30")
        self.net.routes = [(r"^https://(api\.openalex\.org|api\.semanticscholar\.org|export\.arxiv\.org)/", always)]
        bib = os.path.join(self.tmp, "refs.bib")
        with open(bib, "w", encoding="utf-8") as f:
            f.write(sk_jmlr())
        out = os.path.join(self.tmp, "cc", "report.jsonl")
        code, _ = self.gs("cite", "verify", bib, "--out", out)
        r = read_jsonl(out)[0]
        self.assertEqual([i["code"] for i in r["issues"]], ["LOOKUP_FAILED"])
        self.assertGreater(state["n"], 3)  # each source was retried before giving up
        self.assertLessEqual(lit_http._waited[""], cite.RATE_WAIT_TOTAL)



class TitleLabels(unittest.TestCase):
    """An article-type label in front of a title is the same work; an erratum or a reply is not."""

    def test_labels(self):
        cited = "Selecting a Classification Method by Cross-Validation"
        self.assertGreaterEqual(lit.title_score("Technical Note: Selecting a Classification Method by "
                                                "Cross-Validation", cited), 0.99)
        self.assertGreaterEqual(lit.title_score("Selecting a classification method by cross-validation", cited), 0.99)
        self.assertLess(lit.title_score("Erratum: Selecting a Classification Method by Cross-Validation", cited), 0.9)
        self.assertLess(lit.title_score("Reply to: Selecting a Classification Method by Cross-Validation", cited),
                        0.9)


if __name__ == "__main__":
    unittest.main()
