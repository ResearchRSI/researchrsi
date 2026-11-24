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
        for k in ("S2_API_KEY", "OPENALEX_MAILTO"):
            os.environ.pop(k, None)
        lit_http.reset()
        lit_http.FAST_FAIL_HOSTS.clear()
        self.cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self.cwd)
        for p in reversed(self.patches):
            p.stop()
        lit_http.FAST_FAIL_HOSTS.clear()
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
            self.assertEqual(headers["User-Agent"], "labcrew/0.1")
            self.assertNotIn("x-api-key", headers)
            self.assertNotIn("mailto", url)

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
        os.makedirs(os.path.join(self.tmp, ".labcrew"))
        with open(os.path.join(self.tmp, ".labcrew", "config.json"), "w") as f:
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
        self.assertIn("api.semanticscholar.org", lit_http.FAST_FAIL_HOSTS)  # no key: fail fast on S2


if __name__ == "__main__":
    unittest.main()
