"""Fetch one paper's metadata and full text: `researchrsi fetch <paper>`. Standard library only.

Input: an arXiv id or URL, a DOI, an OpenReview URL, a direct PDF URL, a local PDF path, or an exact title.

Writes into <dir>/<slug>/ (default research/papers/<slug>/):
  meta.json   verified metadata, where the text came from, warnings, and an outline (heading -> line)
  paper.md    full text from arXiv HTML: sections, LaTeX math ($...$), tables, captions
  paper.pdf   the PDF when one is reachable (for figures, or when there is no HTML)
  paper.txt   text extracted from the PDF, when a PDF text extractor is available

PDF text extraction uses `pdftotext` (poppler) when it is on the PATH, else the optional `pypdf` package. With
neither, paper.pdf is still saved and a warning says how to get the text; nothing fails.

Prints a one-line JSON summary. Exit code 3 when no full text could be obtained (metadata and abstract only).
Optional env: S2_API_KEY, RESEARCHRSI_MAILTO (see gs/lit_http.py).
"""
import difflib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from html.parser import HTMLParser

from . import lit_http as H

S2_FIELDS = "title,year,authors,venue,externalIds,openAccessPdf,citationCount,abstract,url"
OA_FIELDS = ("id,doi,display_name,publication_year,authorships,primary_location,best_oa_location,locations,ids,"
             "cited_by_count,abstract_inverted_index")
PDF_TOOL_HINT = ("no PDF text extractor: install poppler (pdftotext) or `pip install pypdf` to get paper.txt; "
                 "paper.pdf is saved and can be read directly")

log = H.log


def get(url):
    """(bytes, content type), or None when the server says the resource is absent or forbidden."""
    return H.http_get(url, raw=True, with_type=True, missing=(403, 404, 410), timeout=90)


def s2(path, params=None):
    return H.s2_get(path, {**(params or {}), "fields": S2_FIELDS})


def openalex(path, params=None):
    return H.oa_get(path, params or {})


def norm(t):
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


# ---------------------------------------------------------------- identify + metadata

def identify(s):
    s = s.strip()
    if os.path.isfile(s):
        return "file", os.path.abspath(s)
    m = re.search(r"arxiv\.org/(?:abs|pdf|html)/([^\s?#]+?)(?:\.pdf)?$", s, re.I) or \
        re.match(r"^(?:arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?)$", s, re.I)
    if m:
        return "arxiv", m.group(1)  # version suffix kept; fetch() splits it off
    m = re.search(r"openreview\.net/(?:forum|pdf)\?id=([\w-]+)", s)
    if m:
        return "openreview", m.group(1)
    m = re.match(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)?(10\.\d{4,}/\S+)$", s, re.I)
    if m:
        return "doi", m.group(1).lower()
    if re.match(r"^https?://", s):
        return "url", s
    return "title", s


def meta_from_s2(p):
    ext = p.get("externalIds") or {}
    return {"title": p.get("title"), "year": p.get("year"),
            "authors": [a.get("name") for a in p.get("authors") or []],
            "venue": p.get("venue") or "", "doi": (ext.get("DOI") or "").lower(),
            "arxiv": ext.get("ArXiv") or "", "s2_id": p.get("paperId"),
            "citations": p.get("citationCount"), "abstract": p.get("abstract") or "",
            "oa_pdf": (p.get("openAccessPdf") or {}).get("url") or "", "url": p.get("url")}


def meta_from_openalex(w):
    ids = w.get("ids") or {}
    loc = w.get("best_oa_location") or {}
    arx = ""
    for loc2 in w.get("locations") or []:
        m = re.search(r"arxiv\.org/abs/([^\sv]+)", loc2.get("landing_page_url") or "")
        if m:
            arx = m.group(1)
    inv = w.get("abstract_inverted_index") or {}
    pos = {i: word for word, idxs in inv.items() for i in idxs}
    return {"title": w.get("display_name"), "year": w.get("publication_year"),
            "authors": [(a.get("author") or {}).get("display_name") for a in w.get("authorships") or []],
            "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "",
            "doi": (ids.get("doi") or "").replace("https://doi.org/", "").lower(), "arxiv": arx,
            "openalex": (w.get("id") or "").rsplit("/", 1)[-1], "citations": w.get("cited_by_count"),
            "abstract": " ".join(pos[i] for i in sorted(pos)), "oa_pdf": loc.get("pdf_url") or "",
            "url": w.get("doi") or w.get("id")}


def resolve(kind, v):
    """Verified metadata (dict) or None. Tries Semantic Scholar, then OpenAlex."""
    try:
        if kind == "arxiv":
            p = s2(f"/paper/ARXIV:{v}")
        elif kind == "doi":
            p = s2(f"/paper/DOI:{urllib.parse.quote(v, safe='/')}")
        elif kind == "title":
            d = s2("/paper/search/match", {"query": v})
            p = ((d or {}).get("data") or [None])[0]
            if p and difflib.SequenceMatcher(None, norm(p["title"]), norm(v)).ratio() < 0.9:
                p = None
        else:
            p = None
        if p:
            return meta_from_s2(p)
    except Exception as e:
        log(f"  semantic scholar failed: {e}")
    sel = {"select": OA_FIELDS}
    try:
        if kind == "doi":
            w = openalex(f"/works/doi:{v}", sel)
        elif kind == "arxiv":
            w = openalex(f"/works/doi:10.48550/arxiv.{v}", sel)
        elif kind == "title":
            d = openalex("/works", {"search": v, "per-page": 5, **sel})
            cands = [w for w in (d or {}).get("results", [])
                     if difflib.SequenceMatcher(None, norm(w["display_name"]), norm(v)).ratio() >= 0.9]
            w = cands[0] if cands else None
        else:
            w = None
        if w:
            m = meta_from_openalex(w)
            if kind == "arxiv":
                m["arxiv"] = v
            return m
    except Exception as e:
        log(f"  openalex failed: {e}")
    return None


def arxiv_info(base_id):
    """Latest version, comment and withdrawal status from the arXiv API."""
    got = get(f"{H.ARXIV}?" + urllib.parse.urlencode({"id_list": base_id}))
    if not got:
        return {}
    body = got[0].decode("utf-8", "replace")
    entry = re.search(r"<entry>(.*?)</entry>", body, re.S)
    if not entry:
        return {}
    e = entry.group(1)

    def tag(name):
        m = re.search(rf"<{name}[^>]*>(.*?)</{name}>", e, re.S)
        return html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""

    idm = re.search(r"/abs/[^<]*?v(\d+)", tag("id") or "")
    comment, summary = tag("arxiv:comment"), tag("summary")
    withdrawn = bool(re.search(r"\bwithdrawn?\b", comment + " " + summary[:300], re.I))
    return {"latest_version": int(idm.group(1)) if idm else None, "title": tag("title"),
            "authors": re.findall(r"<name>(.*?)</name>", e), "comment": comment,
            "withdrawn": withdrawn, "summary": summary}


def openalex_oa_pdfs(doi):
    """All PDF links OpenAlex knows for a DOI (publisher, repositories), best first."""
    w = openalex(f"/works/doi:{doi}", {"select": "best_oa_location,locations"})
    if not w:
        return []
    locs = [w.get("best_oa_location") or {}] + (w.get("locations") or [])
    return list(dict.fromkeys(loc["pdf_url"] for loc in locs if loc and loc.get("pdf_url")))


def ids_from_pdf_text(text):
    """arXiv id or DOI printed on the first pages of a PDF (arXiv stamps its id in the margin)."""
    head = text[:6000]
    m = re.search(r"arXiv:(\d{4}\.\d{4,5})(v\d+)?", head)
    if m:
        return "arxiv", m.group(1) + (m.group(2) or "")
    m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>]+[^\s\"<>.,;])", head)
    if m:
        return "doi", m.group(1).lower()
    return None, None


def find_arxiv_by_title(title):
    """Closed-access papers often have an arXiv version that their metadata does not link."""
    # AND of the title's longer words: robust to symbols that differ between sources
    # (e.g. "E 2 VPT" in metadata vs "E^2VPT" on arXiv); candidates are then compared in full.
    words = re.findall(r"[A-Za-z]{4,}", title)[:8]
    if not words:
        return ""
    got = get(f"{H.ARXIV}?" + urllib.parse.urlencode(
        {"search_query": " AND ".join(f"ti:{w}" for w in words), "max_results": 10}))
    if not got:
        return ""
    for entry in re.findall(r"<entry>(.*?)</entry>", got[0].decode("utf-8", "replace"), re.S):
        t = html.unescape(re.search(r"<title>(.*?)</title>", entry, re.S).group(1))
        if difflib.SequenceMatcher(None, norm(t), norm(title)).ratio() >= 0.9:
            return re.sub(r"v\d+$", "", re.search(r"<id>.*?/abs/(.*?)</id>", entry).group(1))
    return ""


def make_slug(meta, fallback):
    if not meta or not meta.get("title"):
        return re.sub(r"[^a-z0-9]+", "-", fallback.lower()).strip("-")[:40] or "paper"
    first = (meta["authors"] or [""])[0] or ""
    surname = norm(first.split()[-1]) if first.split() else "anon"
    stop = {"a", "an", "the", "on", "of", "for", "towards", "toward", "in", "with", "to", "and", "is", "are"}
    word = next((norm(w) for w in meta["title"].split() if len(norm(w)) >= 3 and norm(w) not in stop), "paper")
    return f"{surname}{meta.get('year') or ''}{word}"


# ---------------------------------------------------------------- arXiv HTML -> markdown

class LatexmlToMarkdown(HTMLParser):
    """Converts arXiv's LaTeXML HTML into readable markdown with LaTeX math kept as $...$."""
    BLOCK = {"p", "div", "section", "figure", "figcaption", "li", "ul", "ol", "table", "br",
             "blockquote", "dl", "dt", "dd", "article"}
    SKIP = {"script", "style", "nav", "header", "footer", "button", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.in_article, self.skip, self.math_depth = [], 0, 0, 0
        self.rows = []    # stack of open rows (nested tables open a new one)
        self.cells = []   # stack of open cells: [text parts, colspan]
        self.tables = []  # stack of {"eqn": bool, "rows": rows written so far}

    def emit(self, s):
        if self.cells:
            self.cells[-1][0].append(s)
        else:
            self.out.append(s)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if tag == "article":
            self.in_article += 1
        if not self.in_article:
            return
        if self.math_depth:
            self.math_depth += 1
            return
        if self.skip or tag in self.SKIP or "ltx_page_logo" in cls or "ltx_pagination" in cls:
            self.skip += 1
            return
        if tag == "math":
            tex = re.sub(r"\\color\[rgb\]\{[^}]*\}|\\color\{[^}]*\}", "", a.get("alttext") or "").strip()
            self.emit(f"\n$$ {tex} $$\n" if a.get("display") == "block" else f"${tex}$")
            self.math_depth = 1
        elif re.fullmatch(r"h[1-6]", tag):
            self.emit("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "table":
            self.tables.append({"eqn": "ltx_eqn_table" in cls or "ltx_equationgroup" in cls, "rows": 0})
            self.emit("\n\n")
        elif tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            span = a.get("colspan") or "1"
            self.cells.append([[], int(span) if span.isdigit() else 1])
        elif tag == "img":
            alt = (a.get("alt") or "").strip()
            if alt:
                self.emit(f"[image: {alt}]")
        elif tag == "figcaption":
            self.emit("\n\n> ")
        elif tag in self.BLOCK:
            self.emit("\n\n" if tag in ("p", "section", "figure", "table") else "\n")

    def handle_endtag(self, tag):
        if tag == "article":
            self.in_article = max(0, self.in_article - 1)
        if not self.in_article:
            return
        if self.math_depth:
            self.math_depth -= 1
            return
        if self.skip:
            self.skip -= 1
            return
        if tag in ("td", "th") and self.cells:
            parts, span = self.cells.pop()
            text = re.sub(r"\s+", " ", "".join(parts)).strip().replace("|", "\\|")
            if self.rows:
                # A merged cell is repeated in every column it spans, so columns stay aligned.
                self.rows[-1].extend([text] * span)
            else:
                self.emit(text)
        elif tag == "tr" and self.rows:
            row = self.rows.pop()
            table = self.tables[-1] if self.tables else {"eqn": False, "rows": 0}
            if table["eqn"]:
                # Equation row: math cells become one display line, a "(n)" cell becomes the tag.
                cells = [c for c in row if c]
                eq_tag = next((c for c in cells if re.fullmatch(r"\([\w.]+\)", c)), "")
                math = " ".join(c.strip("$").replace("\\displaystyle", "").strip()
                                for c in cells if c != eq_tag)
                if math:
                    self.out.append(f"\n$$ {math} $$" + (f"   {eq_tag}" if eq_tag else ""))
            elif any(row):
                line = "| " + " | ".join(row) + " |"
                if self.cells:
                    # Table nested inside a cell of an outer table: flatten into that cell.
                    self.cells[-1][0].append(" / ".join(c for c in row if c) + " ; ")
                else:
                    self.out.append("\n" + line)
                    if table["rows"] == 0:
                        self.out.append("\n|" + "---|" * len(row))
                    table["rows"] += 1
        elif tag == "table" and self.tables:
            self.tables.pop()
            self.emit("\n")
        elif re.fullmatch(r"h[1-6]", tag):
            self.emit("\n")
        elif tag in self.BLOCK:
            self.emit("\n")

    def handle_data(self, data):
        if self.in_article and not self.skip and not self.math_depth:
            self.emit(data)

    def markdown(self):
        text = "".join(self.out)
        lines = []
        for line in text.split("\n"):
            line = re.sub(r"[ \t\u00a0]+", " ", line).strip()
            if line.startswith("#"):
                line = re.sub(r"^(#+)\s*", r"\1 ", line)
            lines.append(line)
        text = "\n".join(lines)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"(?m)^(\|.*\|)\n\n(?=\|)", r"\1\n", text)  # keep table rows contiguous
        text = re.sub(r"(?m)^(\|.*\|)\n\n(?=\|)", r"\1\n", text)  # second pass: overlapping matches
        return text.strip() + "\n"


def outline(md):
    return [{"line": i + 1, "heading": line} for i, line in enumerate(md.split("\n")) if re.match(r"#{1,4} ", line)]


def html_to_markdown(raw):
    p = LatexmlToMarkdown()
    p.feed(raw)
    return p.markdown()


# ---------------------------------------------------------------- PDF

def download_pdf(url, path):
    got = get(url)
    if not got:
        return False
    body, ctype = got
    if not body.startswith(b"%PDF"):
        log(f"  {url} did not return a PDF ({ctype})")
        return False
    with open(path, "wb") as f:
        f.write(body)
    return True


def pdf_text_tool():
    """'pdftotext', 'pypdf' or None: which PDF text extractor this machine has."""
    if shutil.which("pdftotext"):
        return "pdftotext"
    try:
        import pypdf  # noqa: F401  (optional dependency)
        return "pypdf"
    except ImportError:
        return None


def pdf_to_text(pdf, txt):
    """pdftotext if installed, else pypdf if importable. Returns True when text was written.
    With neither available it returns False after one clear message; it never raises."""
    exe = shutil.which("pdftotext")
    if exe:
        try:
            subprocess.run([exe, "-layout", "-enc", "UTF-8", pdf, txt], check=True, timeout=120,
                           capture_output=True)
            return os.path.getsize(txt) > 500
        except Exception as e:
            log(f"  pdftotext failed: {e}")
    try:
        import pypdf  # optional
    except ImportError:
        if not exe:
            log(f"  {PDF_TOOL_HINT}")
        return False
    try:
        text = "\n\f".join(pg.extract_text() or "" for pg in pypdf.PdfReader(pdf).pages)
    except Exception as e:
        log(f"  pypdf could not read {pdf}: {e}")
        return False
    with open(txt, "w", encoding="utf-8") as f:
        f.write(text)
    return len(text) > 500


def completeness(md, raw_html):
    """Warnings when the HTML conversion looks partial (LaTeXML sometimes fails on parts of a paper)."""
    heads = " ".join(o["heading"].lower() for o in outline(md))
    warn = []
    if not re.search(r"experiment|evaluation|result|empirical|analysis", heads):
        warn.append("no experiments/results heading")
    if not re.search(r"conclusion|discussion|summary|limitation", heads):
        warn.append("no conclusion heading")
    if not re.search(r"reference|bibliography", heads):
        warn.append("no references heading")
    errors = raw_html.count('class="ltx_ERROR')
    if errors:
        warn.append(f"{errors} LaTeXML conversion errors (macros shown as raw text)")
    return warn


# ---------------------------------------------------------------- main

def fetch(paper, out_dir="research/papers", slug=None, ident=None, no_pdf=False):
    """Fetch one paper. Returns (summary dict, exit code): 0 with full text, 3 with metadata only.
    Raises SystemExit when a title cannot be verified."""
    warnings = []
    kind, v = identify(paper)
    local_pdf = v if kind == "file" else None
    if local_pdf:
        # Identify a local PDF from --id or from the ids printed on its first page.
        tmp_txt = local_pdf + ".tmp.txt"
        k2, v2 = identify(ident) if ident else (None, None)
        if not k2 and pdf_to_text(local_pdf, tmp_txt):
            with open(tmp_txt, encoding="utf-8", errors="replace") as f:
                k2, v2 = ids_from_pdf_text(f.read())
        if os.path.exists(tmp_txt):
            os.remove(tmp_txt)
        if k2 in ("arxiv", "doi"):
            kind, v = k2, v2
            log(f"  local PDF identified as {k2}:{v2}")
        else:
            warnings.append("local PDF could not be identified: metadata unverified; rerun with --id")

    requested_version = None
    if kind == "arxiv":
        m = re.match(r"(.+?)v(\d+)$", v)
        if m:
            v, requested_version = m.group(1), int(m.group(2))
    meta = resolve(kind, v) if kind in ("arxiv", "doi", "title") else None
    if kind == "title" and not meta:
        sys.exit(f"researchrsi fetch: could not verify a paper with this title: {v!r}. Give an arXiv id, DOI or URL.")
    if kind == "arxiv" and meta and not meta.get("arxiv"):
        meta["arxiv"] = v
    arxiv_matched_by_title = False
    if meta and not meta.get("arxiv") and meta.get("title"):
        try:
            meta["arxiv"] = find_arxiv_by_title(meta["title"])
            if meta["arxiv"]:
                arxiv_matched_by_title = True
                log(f"  found arXiv version by title: {meta['arxiv']}")
        except Exception as e:
            log(f"  arXiv title search failed: {e}")

    arx = (meta or {}).get("arxiv") or (v if kind == "arxiv" else "")
    info = {}
    if arx:
        try:
            info = arxiv_info(arx)
        except Exception as e:
            log(f"  arXiv metadata lookup failed: {e}")
        if info.get("withdrawn"):
            warnings.append(f"arXiv says this paper is WITHDRAWN (comment: {info['comment']!r})")
        latest = info.get("latest_version")
        if requested_version and latest and requested_version > latest:
            warnings.append(f"v{requested_version} does not exist; latest is v{latest}, reading that")
            requested_version = latest
        elif requested_version and latest and requested_version != latest:
            warnings.append(f"you asked for v{requested_version}; latest is v{latest}. "
                            f"Reading v{requested_version} as asked")
        if arxiv_matched_by_title and info.get("authors") and meta.get("authors"):
            def surnames(xs):
                return {norm(x.split()[-1]) for x in xs if x and x.split()}
            if not surnames(info["authors"]) & surnames(meta["authors"]):
                warnings.append("arXiv version found by title shares no author surname with the DOI record: "
                                "it may be a different paper; check before using it")
    if meta is not None and not meta.get("abstract") and info.get("summary"):
        meta["abstract"] = info["summary"]  # some Semantic Scholar records omit the abstract
    version = requested_version or info.get("latest_version")
    arx_ref = f"{arx}v{version}" if arx and version else arx

    slug = slug or make_slug(meta, v if not local_pdf else os.path.splitext(os.path.basename(local_pdf))[0])
    out = os.path.normpath(os.path.join(out_dir, slug))
    os.makedirs(out, exist_ok=True)
    log(f"paper: {(meta or {}).get('title') or v}\nfolder: {out}")

    got = {"paper.md": None, "paper.pdf": None, "paper.txt": None}
    md = None
    if arx_ref:
        h = get(f"https://arxiv.org/html/{arx_ref}")
        if h and b"ltx_document" in h[0]:
            raw = h[0].decode("utf-8", "replace")
            md = html_to_markdown(raw)
            if len(md) > 2000:
                with open(os.path.join(out, "paper.md"), "w", encoding="utf-8") as f:
                    f.write(md)
                got["paper.md"] = f"https://arxiv.org/html/{arx_ref}"
                warnings += [f"paper.md may be partial: {w}" for w in completeness(md, raw)]
            else:
                md = None
                warnings.append("arXiv HTML conversion produced almost no text; use the PDF")
        else:
            log("  no arXiv HTML version")

    pdf_path = os.path.join(out, "paper.pdf")
    if not (no_pdf and md):
        candidates = []
        if local_pdf:
            if os.path.abspath(local_pdf) != os.path.abspath(pdf_path):
                shutil.copyfile(local_pdf, pdf_path)
            got["paper.pdf"] = local_pdf
        if kind == "openreview":
            candidates.append(f"https://openreview.net/pdf?id={v}")
        if kind == "url":
            candidates.append(v)
        if arx_ref:
            candidates.append(f"https://arxiv.org/pdf/{arx_ref}")
        if meta and meta.get("oa_pdf"):
            candidates.append(meta["oa_pdf"])
        if meta and meta.get("doi") and not meta["doi"].startswith("10.48550/"):
            try:
                candidates += openalex_oa_pdfs(meta["doi"])
            except Exception as e:
                log(f"  openalex OA lookup failed: {e}")
        for url in dict.fromkeys(candidates):
            if got["paper.pdf"]:
                break
            try:
                if download_pdf(url, pdf_path):
                    got["paper.pdf"] = url
                else:
                    log(f"  no PDF at {url}")
            except Exception as e:
                log(f"  pdf download failed from {url}: {e}")
        if arx_ref and not got["paper.pdf"] and not info.get("withdrawn"):
            warnings.append("arXiv PDF unavailable (the paper may be withdrawn or replaced)")
    # Plain-text copy of the PDF: main text when there is no HTML, cross-check for tables otherwise.
    if got["paper.pdf"]:
        if pdf_to_text(pdf_path, os.path.join(out, "paper.txt")):
            got["paper.txt"] = "text extracted from paper.pdf"
        elif not pdf_text_tool():
            warnings.append(PDF_TOOL_HINT)

    if kind == "openreview" and not got["paper.pdf"]:
        warnings.append("OpenReview blocks automated downloads: ask the user for the PDF and rerun with its path")
    full_text = bool(got["paper.md"] or got["paper.pdf"])
    rec = {"input": paper, "fetched": time.strftime("%Y-%m-%d"), "verified": bool(meta),
           "metadata": {k: v2 for k, v2 in (meta or {}).items() if k != "oa_pdf"},
           "arxiv_version_read": version, "arxiv_comment": info.get("comment", ""),
           "withdrawn": bool(info.get("withdrawn")),
           "files": {k: v2 for k, v2 in got.items() if v2},
           "full_text_available": full_text, "warnings": warnings,
           "outline": outline(md) if md else []}
    with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)

    summary = {"folder": out, "verified": rec["verified"], "title": rec["metadata"].get("title"),
               "arxiv_version": version, "withdrawn": rec["withdrawn"],
               "files": list(rec["files"]), "full_text_available": full_text,
               "sections": len(rec["outline"]), "warnings": warnings}
    return summary, (0 if full_text else 3)


def cmd_fetch(a):
    summary, code = fetch(a.paper, a.dir, a.slug, a.id, a.no_pdf)
    print(json.dumps(summary, ensure_ascii=False))
    for w in summary["warnings"]:
        log(f"WARNING: {w}")
    if code == 3:
        log("NO FULL TEXT: only metadata and abstract are available. Ask the user for the PDF.")
    return code


def add_parsers(sub):
    import argparse
    p = sub.add_parser("fetch", help="fetch one paper's metadata and full text into research/papers/<slug>/",
                       description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paper", help="arXiv id or URL, DOI, OpenReview URL, PDF URL, local PDF, or exact title")
    p.add_argument("--dir", default="research/papers")
    p.add_argument("--slug")
    p.add_argument("--id", help="arXiv id or DOI of a local PDF, when it cannot be read from the PDF")
    p.add_argument("--no-pdf", action="store_true", help="skip the PDF when HTML full text exists")
    p.set_defaults(fn=cmd_fetch)
