"""Citation checking for manuscripts: `researchrsi cite ...`. Standard library only.

Paper lookup is gs/lit.py's resolve(), called in-process.

Subcommands
  extract   .bib / .tex / refs.jsonl  ->  refs.jsonl (one reference per line)
  verify    refs.jsonl or .bib        ->  report.jsonl + report.md (status and issues per reference); exit 1 on errors
  bibtex    report.jsonl              ->  a minimally patched copy of the .bib, changes.md and candidate.bib
  texcheck  main.tex                  ->  missing / unused / duplicate keys + citation contexts; exit 1 on missing keys

Venues. The built-in venue list covers general ML, vision, language and statistics venues. A domain pack adds its
own venues with a `venues.json` in the pack folder, taken from `--pack <name|dir>` or from the session's pack:
  {"venues": {"ACRONYM": "<regex over the lower-cased venue string>"},
   "journals": ["ACRONYM", ...],            (journal venues: a journal extension is a different publication)
   "booktitles": {"ACRONYM": "<canonical booktitle>"}}

Sources. Identity comes from Semantic Scholar, OpenAlex, arXiv and doi.org; venue versions without a DOI (JMLR,
NeurIPS Datasets and Benchmarks, ...) are dated from DBLP, Semantic Scholar, OpenAlex and arXiv journal references.
Rate limits (HTTP 429) are waited out with Retry-After and backoff, within a budget of a few minutes per run.

Optional env: S2_API_KEY, RESEARCHRSI_MAILTO (see gs/lit_http.py). No contact address is sent by default.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse

from . import lit, lit_config, lit_http

log = lit.log


RATE_WAIT_TOTAL, RATE_WAIT_PER_HOST = 300, 180  # seconds a verify run may spend waiting out HTTP 429s


def wait_out_rate_limits():
    """Semantic Scholar's keyless pool and OpenAlex answer bursts with 429. A rate limit says nothing about a
    reference, so verify waits (Retry-After, backoff, slower pacing) within a per-run budget; only a source still
    refusing after that is reported (LOOKUP_FAILED or CHECK_SKIPPED)."""
    lit_http.set_rate_budget(RATE_WAIT_TOTAL, RATE_WAIT_PER_HOST)


# ---------------------------------------------------------------- BibTeX parsing

MONTHS = {m: m for m in ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")}


def _read_value(s, i, strings):
    """Parse one field value starting at s[i]; returns (text, new index). Handles {..}, "..", numbers,
    @string macros and # concatenation."""
    parts = []
    while True:
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            break
        c = s[i]
        if c == "{":
            depth, j = 0, i
            while j < len(s):
                if s[j] == "{":
                    depth += 1
                elif s[j] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            parts.append(s[i + 1:j])
            i = j + 1
        elif c == '"':
            depth, j = 0, i + 1
            while j < len(s) and not (s[j] == '"' and depth == 0):
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            parts.append(s[i + 1:j])
            i = j + 1
        else:
            m = re.match(r"[\w\-.:]+", s[i:])
            if not m:
                break
            tok = m.group(0)
            parts.append(strings.get(tok.lower(), MONTHS.get(tok.lower(), tok)))
            i += len(tok)
        while i < len(s) and s[i].isspace():
            i += 1
        if i < len(s) and s[i] == "#":
            i += 1
            continue
        break
    return "".join(parts), i


def _skip_group(text, i):
    """Index just after the brace/paren group that opens at text[i-1]."""
    open_ch = text[i - 1]
    close_ch = "}" if open_ch == "{" else ")"
    depth = 1
    while i < len(text) and depth:
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
        i += 1
    return i


def parse_bib(text):
    """Entries with their character span in `text`, so a corrected file can patch them in place.
    Lines starting with % are comments for biber and most tools; they are blanked (same length, so
    spans stay valid) so that a commented-out entry is not verified as if it were cited."""
    text = re.sub(r"(?m)^[ \t]*%.*$", lambda m: " " * len(m.group(0)), text.replace("\ufeff", " ", 1))
    entries, strings, pos = [], {}, 0
    head = re.compile(r"@\s*(\w+)\s*[{(]")
    while True:
        m = head.search(text, pos)
        if not m:
            break
        etype = m.group(1).lower()
        i = m.end()
        line = text.count("\n", 0, m.start()) + 1
        if etype in ("comment", "preamble"):
            pos = _skip_group(text, i)  # everything inside @comment{...} is ignored
            continue
        if etype == "string":
            name = re.match(r"\s*(\w+)\s*=", text[i:])
            if name:
                val, _ = _read_value(text, i + name.end(), strings)
                strings[name.group(1).lower()] = val
            pos = _skip_group(text, i)
            continue
        km = re.match(r"\s*([^,\s]+)\s*,", text[i:])
        if not km:
            pos = i
            continue
        key = km.group(1)
        i += km.end()
        fields = {}
        while i < len(text):
            fm = re.match(r"\s*([\w\-:]+)\s*=", text[i:])
            if not fm:
                break
            val, i = _read_value(text, i + fm.end(), strings)
            fields[fm.group(1).lower()] = re.sub(r"\s+", " ", val).strip()
            while i < len(text) and text[i] in " \t\r\n,":
                i += 1
            if i < len(text) and text[i] in "})":
                break
        end = i + 1 if i < len(text) and text[i] in "})" else i
        entries.append({"key": key, "type": etype, "fields": fields, "line": line, "span": [m.start(), end]})
        pos = max(i + 1, m.end())
    return entries


def delatex(s):
    """Rough LaTeX -> plain text for comparison (accents, including nested ones, braces, macros)."""
    s = s or ""
    for _ in range(3):  # nested accents such as {\~{\^e}}
        s = re.sub(r"\\[`'^\"~=.uvHtcdbkr]\s*\{?\s*([A-Za-z])\}?", r"\1", s)
        s = re.sub(r"\{([A-Za-z])\}", r"\1", s)
    s = re.sub(r"\\(ss|ae|AE|oe|OE|aa|AA|o|O|l|L|i|j|DJ|dj)\b",
               lambda m: {"ss": "ss", "ae": "ae", "AE": "AE", "oe": "oe", "OE": "OE", "aa": "a", "AA": "A",
                          "o": "o", "O": "O", "l": "l", "L": "L", "i": "i", "j": "j", "DJ": "D",
                          "dj": "d"}[m.group(1)], s)
    s = re.sub(r"\\(textit|textbf|emph|textrm|textsc|mathrm|mathbf|text)\s*", "", s)
    s = s.replace("{", "").replace("}", "").replace("~", " ").replace("\\&", "&")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).strip()


def bib_authors(field):
    """BibTeX author field -> list of (surname, full). 'and others' -> marker ('', 'others')."""
    out = []
    for name in re.split(r"\s+and\s+", field or ""):
        name = delatex(name).strip()
        if not name:
            continue
        if name.lower() == "others":
            out.append(("", "others"))
            continue
        surname = name.split(",")[0] if "," in name else name.split()[-1]
        out.append((lit.norm_title(surname), name))
    return out


def surname(full):
    full = delatex(full)
    if "," in full:
        return lit.norm_title(full.split(",")[0])
    parts = full.split()
    return lit.norm_title(parts[-1]) if parts else ""


def same_surname(a, b):
    """Surnames match, allowing multi-word surnames on one side only: 'debrabandere' vs 'brabandere',
    'vangool' vs 'gool', 'vandenoord' vs 'oord'."""
    if not a or not b:
        return False
    return a == b or (min(len(a), len(b)) >= 3 and (a.endswith(b) or b.endswith(a)))


# ---------------------------------------------------------------- extract

ARXIV_RE = re.compile(r"(?:arxiv[:\s/]*|abs/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>{}]+[^\s\"<>{}.,;])")


def ref_from_bib(e, source=""):
    f = e["fields"]
    text = " ".join(f.values())
    arx = f.get("eprint", "") if "arxiv" in (f.get("archiveprefix", "") + f.get("eprinttype", "")).lower() else ""
    if not arx:
        m = ARXIV_RE.search(text)
        arx = m.group(1) if m else ""
    doi = f.get("doi", "")
    if not doi:
        m = DOI_RE.search(f.get("url", "") + " " + f.get("note", ""))
        doi = m.group(1) if m else ""
    if lit.is_placeholder_doi(doi):
        doi = ""  # ACM's 10.5555 prefix is not a registered DOI: verify through title, authors and year
    # An arXiv DOI (10.48550/arXiv.X) is the preprint itself: verify it through its arXiv id.
    m = re.match(r"10\.48550/arxiv\.(.+)", lit.norm_doi(doi))
    if m:
        arx, doi = arx or m.group(1), ""
    # BibTeX and biblatex field names (journaltitle, eventtitle, date) are both understood.
    venue = (f.get("booktitle") or f.get("journal") or f.get("journaltitle") or f.get("eventtitle")
             or f.get("howpublished") or f.get("publisher") or "")
    year = f.get("year") or (re.match(r"\d{4}", f.get("date", "")) or [""])[0]
    return {"key": e["key"], "type": e["type"], "line": e["line"], "title": delatex(f.get("title", "")),
            "authors": f.get("author", ""), "year": year, "venue": delatex(venue),
            "doi": lit.norm_doi(doi), "arxiv": lit.norm_arxiv(arx),
            "url": f.get("url", "") or (re.search(r"https?://[^\s}]+", f.get("howpublished", "")) or [""])[0],
            "fields": f, "source": os.path.abspath(source) if source else "", "span": e.get("span")}


def cmd_extract(a):
    refs = []
    for path in a.inputs:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if path.endswith(".bib"):
            got = [ref_from_bib(e, path) for e in parse_bib(text)]
        elif path.endswith(".jsonl"):
            got = [json.loads(l) for l in text.splitlines() if l.strip()]
        elif path.endswith(".tex"):
            got = []
            for m in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}(.*?)(?=\\bibitem|\\end\{thebibliography\})",
                                 strip_comments(text), re.S):
                body = re.sub(r"\s+", " ", m.group(2))
                dm, am = DOI_RE.search(body), ARXIV_RE.search(body)
                got.append({"key": m.group(1), "type": "bibitem", "raw": delatex(body),
                            "title": "", "authors": "", "year": "", "venue": "",
                            "doi": lit.norm_doi(dm.group(1)) if dm else "", "arxiv": am.group(1) if am else ""})
            if not got:
                sys.exit(f"{path}: no \\bibitem entries. For a .bib bibliography, pass the .bib file.")
        else:
            sys.exit(f"{path}: unsupported format. Use .bib, .tex (thebibliography) or refs.jsonl "
                     "(one JSON object per line with key, title, authors, year, venue, doi, arxiv).")
        log(f"  {path}: {len(got)} references")
        refs += got
    lit.write_jsonl(a.out, refs)
    log(f"wrote {len(refs)} references to {a.out}")
    return 0


# ---------------------------------------------------------------- verify

VENUES = {  # acronym -> regex over a normalized (lowercase) venue string
    "NeurIPS": r"neurips|nips\b|neural information processing systems",
    "ICML": r"\bicml\b|international conference on machine learning",
    "ICLR": r"\biclr\b|learning representations",
    "CVPR": r"\bcvpr\b|computer vision and pattern recognition",
    "ICCV": r"\biccv\b|international conference on computer vision",
    "ECCV": r"\beccv\b|european conference on computer vision",
    "AAAI": r"\baaai\b",
    "IJCAI": r"\bijcai\b|international joint conference on artificial intelligence",
    "ACL": r"\bacl\b|annual meeting of the association for computational linguistics",
    "EMNLP": r"\bemnlp\b|empirical methods in natural language processing",
    "NAACL": r"\bnaacl\b|north american chapter",
    "TPAMI": r"\btpami\b|pattern analysis and machine intelligence|pattern anal\. ?mach\. ?intell",
    "IJCV": r"\bijcv\b|international journal of computer vision",
    "JMLR": r"\bjmlr\b|journal of machine learning research|j\. ?mach\. ?learn\. ?res",
    "TMLR": r"\btmlr\b|transactions on machine learning research",
    "KDD": r"\bkdd\b|knowledge discovery and data mining",
    "WACV": r"\bwacv\b|winter conference on applications of computer vision",
    "AISTATS": r"\baistats\b|artificial intelligence and statistics",
    "UAI": r"\buai\b|uncertainty in artificial intelligence",
    "COLT": r"\bcolt\b|conference on learning theory",
    "Interspeech": r"interspeech",
    "ICASSP": r"\bicassp\b|acoustics, speech and signal processing",
}
PREPRINT_RE = re.compile(r"arxiv|corr\b|preprint|biorxiv|medrxiv|ssrn", re.I)
BOOKTITLE = {
    "NeurIPS": "Advances in Neural Information Processing Systems",
    "ICML": "Proceedings of the International Conference on Machine Learning",
    "ICLR": "International Conference on Learning Representations",
    "CVPR": "Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition",
    "ICCV": "Proceedings of the IEEE/CVF International Conference on Computer Vision",
    "ECCV": "European Conference on Computer Vision",
    "AAAI": "Proceedings of the AAAI Conference on Artificial Intelligence",
    "TMLR": "Transactions on Machine Learning Research",
    "JMLR": "Journal of Machine Learning Research",
}


JOURNALS = {"TPAMI", "IJCV", "JMLR", "TMLR"}
CORE = (dict(VENUES), set(JOURNALS), dict(BOOKTITLE))


def load_pack_venues(spec=None, session=None):
    """Reset the venue tables to the built-in ones, then add the pack's venues.json (if any). Returns the pack folder, or None."""
    VENUES.clear(), VENUES.update(CORE[0])
    JOURNALS.clear(), JOURNALS.update(CORE[1])
    BOOKTITLE.clear(), BOOKTITLE.update(CORE[2])
    data = lit_config.pack_file("venues.json", spec, session)
    if not data:
        return None
    VENUES.update({k: v for k, v in (data.get("venues") or {}).items() if isinstance(v, str)})
    JOURNALS.update(x for x in data.get("journals") or [] if isinstance(x, str))
    BOOKTITLE.update({k: v for k, v in (data.get("booktitles") or {}).items() if isinstance(v, str)})
    return lit_config.pack_dir(spec, session)


def venue_tags(v):
    """Recognized venues in a venue string. Workshops get their own tag, so a CVPR workshop paper
    is never rewritten as a main-conference paper."""
    v = (v or "").lower()
    if "workshop" in v:
        return {"Workshop"}
    return {k for k, rx in VENUES.items() if re.search(rx, v)}


_CSL = {}


def doi_csl(doi):
    """Registered metadata of a DOI (CSL JSON from doi.org), cached. None if it does not resolve."""
    if doi not in _CSL:
        try:
            _CSL[doi] = lit.http_get(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", host_gap=0.3,
                                     headers={"Accept": "application/vnd.citationstyles.csl+json"})
        except Exception as e:
            log(f"    doi.org lookup failed for {doi}: {e}")
            _CSL[doi] = None
    return _CSL[doi]


def doi_check(doi, title, year):
    """Is this DOI really the paper's own DOI? Rejects DOIs for other papers and later re-deposits
    (seen in practice: a 2025 'posted-content' DOI from an unrelated publisher for a 2017 paper)."""
    if not doi:
        return False, "no DOI"
    if lit.is_placeholder_doi(doi):
        return False, "placeholder DOI (not registered)"
    if doi.startswith("10.48550/"):
        return True, "arXiv DOI"
    c = doi_csl(doi)
    if not c:
        return False, "DOI does not resolve at doi.org"
    t = c.get("title") or ""
    t = t[0] if isinstance(t, list) else t
    if lit.title_score(t, title) < 0.9:
        return False, f"DOI is registered for a different title: {t!r}"
    issued = ((c.get("issued") or {}).get("date-parts") or [[None]])[0][0]
    # A journal article or proceedings paper may appear years after its preprint, so the year rule
    # applies only to other DOI types (re-uploads, datasets, "other").
    published_type = c.get("type") in ("journal-article", "proceedings-article", "book-chapter", "paper-conference")
    if issued and year and str(year).isdigit() and abs(int(issued) - int(year)) > 1 and not published_type:
        return False, f"DOI was registered for {issued}, paper is from {year} (likely a re-deposit)"
    if c.get("type") == "posted-content" and not re.search(r"arxiv|biorxiv|medrxiv|ssrn|research square|preprints",
                                                           (c.get("publisher") or "").lower()):
        return False, f"DOI is a 'posted-content' deposit by {c.get('publisher')!r}, not the publication"
    return True, "ok"


def extra_info(rec):
    """Retraction flag (OpenAlex), publication venue and type (S2), withdrawal (arXiv).
    Each check is optional: a failure is recorded in skipped_checks, never fatal."""
    info = {"retracted": False, "withdrawn": False, "s2_venue": "", "s2_journal": "", "skipped_checks": [],
            "pub_types": [], "pub_date": "", "authors": [a.strip() for a in rec["authors"].split(";") if a.strip()],
            "venue_versions": [], "status_checked": time.strftime("%Y-%m-%d")}
    if rec.get("openalex"):
        try:
            w = lit.oa_get(f"/works/{rec['openalex']}",
                           {"select": "is_retracted,publication_year,authorships,primary_location,locations"})
            if w:
                info["retracted"] = bool(w.get("is_retracted"))
                names = [(a.get("author") or {}).get("display_name", "") for a in w.get("authorships") or []]
                for loc in [w.get("primary_location") or {}] + list(w.get("locations") or []):
                    src = (loc or {}).get("source") or {}
                    if src.get("type") in OA_VENUE_TYPES:
                        add_version(info, src.get("display_name"), w.get("publication_year"), names, "OpenAlex",
                                    src.get("type"))
        except Exception as e:
            info["skipped_checks"].append(f"retraction (OpenAlex: {e})")
    else:
        info["skipped_checks"].append("retraction (no OpenAlex record for this work)")
    if rec.get("s2_id"):
        try:
            p = lit.s2_get(f"/paper/{rec['s2_id']}",
                           {"fields": "venue,publicationVenue,journal,publicationTypes,publicationDate,year,authors"})
        except Exception as e:
            p = None
            info["skipped_checks"].append(f"venue and author list (Semantic Scholar: {e})")
        if p:
            pv = p.get("publicationVenue") or {}
            info["s2_venue"] = pv.get("name") or p.get("venue") or ""
            info["s2_journal"] = (p.get("journal") or {}).get("name") or ""
            info["pub_types"] = p.get("publicationTypes") or []
            info["pub_date"] = p.get("publicationDate") or ""
            if p.get("authors"):
                info["authors"] = [x.get("name", "") for x in p["authors"]]
            add_version(info, info["s2_venue"] or info["s2_journal"], p.get("year"), info["authors"],
                        "Semantic Scholar")
    if rec.get("arxiv"):
        try:
            body = lit.http_get("https://export.arxiv.org/api/query?" +
                                urllib.parse.urlencode({"id_list": rec["arxiv"]}), host_gap=3.1, raw=True)
            text = body.decode("utf-8", "replace")
            comment = re.search(r"<arxiv:comment[^>]*>(.*?)</arxiv:comment>", text, re.S)
            summary = re.search(r"<summary>(.*?)</summary>", text, re.S)
            blob = (comment.group(1) if comment else "") + " " + (summary.group(1)[:300] if summary else "")
            info["withdrawn"] = bool(re.search(r"\bwithdrawn?\b", blob, re.I))
            info["arxiv_comment"] = re.sub(r"\s+", " ", comment.group(1)).strip() if comment else ""
            jref = re.search(r"<arxiv:journal_ref[^>]*>(.*?)</arxiv:journal_ref>", text, re.S)
            if jref:
                jref = re.sub(r"\s+", " ", jref.group(1)).strip()
                add_version(info, jref, year_in(jref), [], "arXiv journal reference")
            names = [re.sub(r"\s+", " ", n).strip() for n in re.findall(r"<name>(.*?)</name>", text, re.S)]
            if names:
                info.setdefault("author_lists", []).append(names)  # the arXiv version's own author list
        except Exception as e:
            info["skipped_checks"].append(f"withdrawal (arXiv: {e})")
    elif not rec.get("doi"):
        # Found without an arXiv id or DOI (e.g. by title while Semantic Scholar was unavailable): the arXiv record
        # of the same work, if any, can carry the venue in its journal reference.
        try:
            ax = lit.resolve_arxiv_title(rec["title"])
            first = surname((rec["authors"].split(";") or [""])[0])
            if ax and lit.title_score(ax["title"], rec["title"]) >= 0.9 and \
                    (not first or same_surname(first, surname(ax["authors"].split(";")[0]))):
                add_version(info, ax["venue"], year_in(ax["venue"]), [], "arXiv journal reference")
                info.setdefault("author_lists", []).append([a.strip() for a in ax["authors"].split(";") if a.strip()])
        except Exception as e:
            log(f"    arXiv title lookup failed: {e}")
    if not rec.get("doi") and not DBLP_DOWN:
        # No DOI for the published version (JMLR, NeurIPS Datasets and Benchmarks, many proceedings): DBLP lists
        # the venue record with its own year and author list. It is optional: when it cannot be reached, it is
        # noted once and left out for the rest of the run.
        try:
            for v in dblp_versions(rec):
                add_version(info, v["venue"], v["year"], v["authors"], "DBLP")
        except Exception as e:
            DBLP_DOWN.append(str(e))
            info["skipped_checks"].append(f"venue versions (DBLP: {e}; not queried again in this run)")
    return info


DBLP_DOWN = []  # set when DBLP fails in this run (verify clears it)


OA_VENUE_TYPES = ("journal", "conference", "book series", "ebook platform")
DBLP_VENUE_TYPES = ("Journal Articles", "Conference and Workshop Papers", "Parts in Books or Collections")


def unique_authors(names):
    """An author list without the duplicates some databases carry ('R. Weiss' and 'Ron J. Weiss' for one person)."""
    out, seen = [], set()
    for n in names or []:
        n = (n or "").strip()
        parts = delatex(n).replace(",", " ").split()
        key = (surname(n), (parts[0][:1].lower() if "," not in n else (parts[1][:1].lower() if len(parts) > 1 else ""))
               if parts else "")
        if n and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def year_in(s):
    m = re.findall(r"\b(?:19|20)\d{2}\b", s or "")
    return m[-1] if m else ""


def add_version(info, venue, year, authors, source, source_type=""):
    """Record a publication venue reported for this work (journal or proceedings; never a repository copy or a
    preprint server), with the year and author list that source gives for that version."""
    venue = re.sub(r"\s+", " ", delatex(venue or "")).strip()
    if not venue or lit.is_repository(venue, source_type) or PREPRINT_RE.search(venue):
        return
    v = {"venue": venue, "year": str(year or ""), "authors": [a for a in authors or [] if a], "source": source}
    if not any(x["venue"].lower() == venue.lower() and x["year"] == v["year"] and x["source"] == source
               for x in info.setdefault("venue_versions", [])):
        info["venue_versions"].append(v)


def dblp_versions(rec):
    """Venue records in DBLP with the same title and first author as `rec` (CoRR preprints left out)."""
    title = re.sub(r"[^\w\s-]", " ", rec.get("title") or "").strip()
    if not title:
        return []
    d = lit_http.dblp_get({"q": title, "h": 10})
    hits = (((d or {}).get("result") or {}).get("hits") or {}).get("hit") or []
    first = surname(([a for a in rec.get("authors", "").split(";") if a.strip()] or [""])[0])
    out = []
    for h in hits if isinstance(hits, list) else [hits]:
        i = (h or {}).get("info") or {}
        if i.get("type") not in DBLP_VENUE_TYPES or lit.title_score(i.get("title", ""), rec["title"]) < 0.9:
            continue
        au = (i.get("authors") or {}).get("author") or []
        names = [re.sub(r"\s+\d{4}$", "", a.get("text", "") if isinstance(a, dict) else str(a))
                 for a in (au if isinstance(au, list) else [au])]
        if first and names and not same_surname(first, surname(names[0])):
            continue  # same title, other authors: a different work
        venue = i.get("venue") or ""
        out.append({"venue": " ".join(venue) if isinstance(venue, list) else venue, "year": i.get("year", ""),
                    "authors": names})
    return out


def best_venue(rec, info):
    """The publication venue: a journal or proceedings, never a preprint server or a repository copy."""
    for v in (info.get("s2_venue"), info.get("s2_journal"), rec.get("venue")):
        if v and not PREPRINT_RE.search(v) and not lit.is_repository(v):
            return v
    return next((v["venue"] for v in info.get("venue_versions") or []), "")


NON_PAPER_TYPES = {"misc", "online", "software", "dataset", "electronic", "manual", "www", "webpage"}


def title_only_conflict(ref, rec):
    """For a match found by title alone: None if authors and year agree, else an explanation."""
    rec_authors = [a.strip() for a in rec.get("authors", "").split(";") if a.strip()]
    named = [s for s, full in bib_authors(ref.get("authors", "")) if full != "others"]
    problems = []
    if named and rec_authors and not same_surname(named[0], surname(rec_authors[0])):
        problems.append(f"first author {rec_authors[0]!r}")
    y = str(ref.get("year", "")).strip()[:4]
    known = {int(rec["year"])} if str(rec.get("year", "")).isdigit() else set()
    if rec.get("doi") and doi_check(rec["doi"], rec["title"], rec.get("year"))[0]:
        issued = (((doi_csl(rec["doi"]) or {}).get("issued") or {}).get("date-parts") or [[None]])[0][0]
        if issued:
            known.add(int(issued))  # the publication year can be years after the preprint
    if y.isdigit() and known and all(abs(int(y) - k) > 1 for k in known):
        problems.append(f"year {'/'.join(str(k) for k in sorted(known))}")
    if not problems:
        return None
    return (f"a paper with this title exists ({rec['title']!r}, {rec.get('venue') or 'no venue'}), but its "
            f"{' and '.join(problems)} differ from the citation. It may be a different paper with the same title, "
            "or the citation's authors/year are wrong. Check which paper is meant; add its DOI or arXiv id")


def find_by_title_and_author(ref):
    """OpenAlex search on title + first-author surname; returns a verified record or None."""
    named = [(s, full) for s, full in bib_authors(ref.get("authors", "")) if full != "others"]
    if not named or not ref.get("title"):
        return None
    first = named[0][1].split(",")[0] if "," in named[0][1] else named[0][1].split()[-1]
    # Both as filters: a plain search on "Deep Learning LeCun" ranks other papers first.
    title_q = re.sub(r"[,:|()]", " ", ref["title"]).strip()
    try:
        d = lit.oa_get("/works", {"filter": f"title.search:{title_q},raw_author_name.search:{first}",
                                  "per-page": 25, "select": lit.OA_SELECT})
    except Exception as e:
        log(f"    author-aware search failed: {e}")
        return None
    for w in (d or {}).get("results", []):
        r = lit.from_oa(w, "lookup")
        if not r or lit.title_score(r["title"], ref["title"]) < 0.9:
            continue
        cand = dict(r)
        if title_only_conflict(ref, cand) is None:
            # Complete it from both databases through its identifier.
            full, ok, _ = lit.resolve(cand["doi"] or (f"arxiv:{cand['arxiv']}" if cand["arxiv"] else cand["openalex"]))
            return full if ok and title_only_conflict(ref, full) is None else cand
    return None


def check_url(ref):
    """Software, datasets, websites: confirm the URL answers instead of looking for a paper."""
    try:
        body = lit.http_get(ref["url"], host_gap=0.5, raw=True, tries=2)
        alive = body is not None
    except Exception:
        alive = False
    if alive:
        return {"status": "ok", "match": None,
                "issues": [("info", "NOT_A_PAPER", f"{ref['type']} entry, not a paper; URL reachable: {ref['url']}")]}
    return {"status": "fix", "match": None,
            "issues": [("warn", "URL_BROKEN", f"{ref['type']} entry, not a paper; URL does not respond: {ref['url']}")]}


STATUS_MAX_AGE_DAYS = 7
REFRESH = False  # set by `verify --refresh`


def cache_usable(entry):
    """Reuse only complete, recent, successful lookups. Failures, partial results (a check skipped
    because of a rate limit) and status checks older than a week are looked up again."""
    if REFRESH or not entry or not entry[1]:
        return False
    info = entry[3] or {}
    transient = [s for s in info.get("skipped_checks", []) if "no OpenAlex record" not in s
                 and not s.startswith("venue versions (DBLP")]  # DBLP is optional: its absence is not retried
    if transient:
        return False
    checked = info.get("status_checked", "")
    try:
        age = (time.time() - time.mktime(time.strptime(checked, "%Y-%m-%d"))) / 86400
    except ValueError:
        return False
    return age <= STATUS_MAX_AGE_DAYS


def check_ref(ref, cache):
    """Resolve one reference and compare it with the verified record."""
    issues = []
    if lit.is_placeholder_doi(ref.get("doi")):
        ref = {**ref, "doi": ""}  # ACM's 10.5555 prefix: no registered DOI, so identify by title
    ident = ref.get("doi") or (f"arxiv:{ref['arxiv']}" if ref.get("arxiv") else "") or ref.get("title") or ref.get("raw", "")
    if not ident:
        return {"status": "error", "issues": [("error", "NO_IDENTIFIER", "no title, DOI or arXiv id to look up")]}
    def lookup(key):
        if not cache_usable(cache.get(key)):
            r, k, s = lit.resolve(key)
            errors = list(lit.LAST_ERRORS)
            if r and k:
                info = extra_info(r)
                if errors:
                    # Identified, but a source was unavailable: venue and version evidence may be
                    # incomplete. Recorded as a skipped check (and therefore not reused from cache).
                    info["skipped_checks"].append("venue/version evidence incomplete ("
                                                  + "; ".join(errors)[:200] + ")")
            else:
                info = {"lookup_errors": errors}
            cache[key] = (r, k, s, info)
        return cache[key]

    rec, ok, score, info = lookup(ident)
    if (not ok or not rec) and info.get("lookup_errors"):
        # A source could not be queried (network, rate limit): that is not evidence about the reference.
        return {"status": "error", "match": None,
                "issues": [("error", "LOOKUP_FAILED", "a source could not be queried ("
                            + "; ".join(info["lookup_errors"])[:300] + "). Rerun verify later; "
                            "this says nothing about the reference itself")]}
    if not ok or not rec:
        # An id that resolves to nothing, or a title with no close match. (The failed id stays cached
        # as a failure, so a rerun reports the same thing.)
        detail = f"closest candidate: {rec['title']!r} (similarity {score})" if rec else "no candidate"
        if ref.get("title") and (ref.get("doi") or ref.get("arxiv")):
            rec2, ok2, _, info2 = lookup(ref["title"])
            if ok2 and title_only_conflict(ref, rec2) is None and \
                    lit.title_score(rec2["title"], ref["title"]) >= 0.9:
                issues.append(("error", "BAD_IDENTIFIER", f"the DOI/arXiv id did not resolve; the title matches "
                                                         f"{rec2['title']!r} ({rec2.get('doi') or rec2.get('arxiv')})"))
                return finish({**ref, "doi": "", "arxiv": ""}, rec2, info2, issues)
        if ref.get("type") in NON_PAPER_TYPES and ref.get("url"):
            return check_url(ref)
        return {"status": "error", "match": None,
                "issues": [("error", "NOT_FOUND", f"not verified in the sources checked (Semantic Scholar, "
                                                  f"OpenAlex, arXiv); {detail}. This alone does not prove the "
                                                  f"reference is fabricated")]}
    if not (ref.get("doi") or ref.get("arxiv")):
        # Found by title only: a same-titled paper by other authors is a different paper, never a fix.
        named = [s for s, full in bib_authors(ref.get("authors", "")) if full != "others"]
        if not named and not str(ref.get("year", "")).strip():
            issues.append(("warn", "IDENTITY_WEAK", "matched by title only; the entry has no authors or year "
                                                    "to confirm it is the same work. Not changed automatically"))
        conflict = title_only_conflict(ref, rec)
        if conflict:
            # Generic titles ("Deep Learning") are shared by several works: search again with the
            # cited first author, and accept only a candidate whose title, author and year all agree.
            alt = find_by_title_and_author(ref)
            if alt:
                rec, info = alt, extra_info(alt)
                issues.append(("info", "SHARED_TITLE", "other works share this title; matched using the first author"))
            else:
                return {"status": "error", "match": None, "issues": [("error", "AMBIGUOUS_MATCH", conflict)]}
    if ref.get("title"):
        sim = lit.title_score(ref["title"], rec["title"])
        if sim < 0.6 and (ref.get("doi") or ref.get("arxiv")):
            # The identifier belongs to another paper. Find the paper the title describes.
            rec2, ok2, _ = lit.resolve(ref["title"])
            if ok2:
                issues.append(("error", "BAD_IDENTIFIER",
                               f"{'DOI ' + ref['doi'] if ref.get('doi') else 'arXiv ' + ref['arxiv']} belongs to "
                               f"{rec['title']!r}; the cited title is {rec2['title']!r} "
                               f"({rec2.get('doi') or 'arXiv ' + rec2.get('arxiv', '')}). Check which one you meant"))
                ref = {**ref, "doi": "", "arxiv": ""}  # compare the rest against the title's paper
                return finish(ref, rec2, extra_info(rec2), issues)
        if sim < 0.9:
            sev = "error" if sim < 0.6 else "warn"
            hint = ""
            if sev == "error":
                hint = ("; arXiv titles can change between versions, so check the version history at "
                        f"https://arxiv.org/abs/{ref['arxiv']} before assuming a wrong id") if ref.get("arxiv") else \
                    "; the identifier may point to a different paper"
            issues.append((sev, "TITLE_MISMATCH", f"bib title {ref['title']!r} vs verified {rec['title']!r} "
                                                  f"(similarity {sim:.2f}){hint}"))
    return finish(ref, rec, info, issues)


def finish(ref, rec, info, issues):
    rec = dict(rec)
    doi_year, doi_venues = "", []
    if lit.is_placeholder_doi(rec.get("doi")):
        rec["doi"] = ""  # e.g. a cached record from before placeholders were dropped
    versions = info.get("venue_versions") or []
    if rec.get("doi"):
        ok, why = doi_check(rec["doi"], rec["title"], rec.get("year"))
        if not ok:
            issues.append(("info", "DOI_REJECTED", f"database DOI {rec['doi']} not used: {why}"))
            rec["doi"] = ""
        elif not rec["doi"].startswith("10.48550/"):
            # A verified DOI's registered data is the authoritative publication year and venue.
            c = doi_csl(rec["doi"]) or {}
            doi_year = str((((c.get("issued") or {}).get("date-parts") or [[""]])[0][0]) or "")
            ct = c.get("container-title") or []
            doi_venues = ([ct] if isinstance(ct, str) else list(ct)) + [(c.get("event") or {}).get("name", "")
                                                                        if isinstance(c.get("event"), dict) else c.get("event") or ""]
            doi_venues = [v for v in doi_venues if v]
    if ref.get("doi") and not ref["doi"].startswith("10.48550/"):
        ok, why = doi_check(ref["doi"], rec["title"], rec.get("year"))
        if not ok:
            issues.append(("error", "BAD_DOI", f"the cited DOI {ref['doi']} is wrong: {why}"))
    for s in info.get("skipped_checks", []):
        # Warn when the entry's evidence is really incomplete. Semantic Scholar only adds detail
        # when OpenAlex already supplied the record, so its absence is then a note (summarized at
        # the top of report.md); a check that cannot apply (no OpenAlex record) is also a note.
        s2_only = ("semanticscholar" in s or "s2:" in s or "Semantic Scholar" in s) and rec.get("openalex")
        # DBLP only adds venue versions without a DOI; its absence leaves the other sources' evidence intact.
        note = "no OpenAlex record" in s or s2_only or s.startswith("venue versions (DBLP")
        issues.append(("info" if note else "warn", "CHECK_SKIPPED", s))
    found_authors = info.get("authors") or [a.strip() for a in rec["authors"].split(";") if a.strip()]
    if ref.get("authors"):
        ba = bib_authors(ref["authors"])
        named = [s for s, full in ba if full != "others"]
        has_others = any(full == "others" for _, full in ba)
        if named and found_authors:
            # Versions can list different authors (scikit-learn: 16 in JMLR, 19 on arXiv v4). Compare with the
            # version whose list fits the citation best.
            def misfit(names):
                sn = [surname(x) for x in names]
                missing = sum(not any(same_surname(n, f) for f in sn) for n in named)
                return (not same_surname(named[0], sn[0]), missing, 0 if has_others else abs(len(named) - len(names)))
            lists = [unique_authors(x) for x in [found_authors, [a.strip() for a in rec["authors"].split(";")]]
                     + list(info.get("author_lists") or []) + [v["authors"] for v in versions]]
            lists = [x for x in lists if x]
            found_authors = min(lists, key=misfit)
            found_surnames = [surname(x) for x in found_authors]
            first_ok = same_surname(named[0], found_surnames[0])
            if not first_ok:
                issues.append(("error", "FIRST_AUTHOR_MISMATCH",
                               f"bib first author {ba[0][1]!r} vs verified {found_authors[0]!r}"))
            missing = [n for n in named if not any(same_surname(n, f) for f in found_surnames)]
            count_off = not has_others and len(named) != len(found_authors)
            # The cited venue is a known version whose own author list no reachable source gives (the arXiv
            # journal reference names the venue, not its authors): the count cannot be compared with it.
            t_cited = venue_tags(ref.get("venue", ""))
            cited = [v for v in versions if t_cited & venue_tags(v["venue"])]
            venue_unlisted = bool(cited) and not any(v["authors"] for v in cited)
            if (count_off or missing) and first_ok and (len({tuple(x) for x in lists}) > 1 or venue_unlisted):
                # The versions disagree among themselves (an author added on arXiv, a name merged in one database).
                # A citation whose every author appears in some version, with a count inside the versions' range
                # (or a venue version of unknown length), matches one of them.
                pool = [surname(x) for lst in lists for x in lst]
                counts = [len(x) for x in lists]
                if all(any(same_surname(n, f) for f in pool) for n in named) and \
                        (has_others or venue_unlisted or min(counts) <= len(named) <= max(counts)):
                    count_off, missing = False, []
                    issues.append(("info", "AUTHORS_VARY",
                                   f"author lists differ between versions ({min(counts)} to {max(counts)} authors"
                                   + ("; none known for the cited venue version" if venue_unlisted else "")
                                   + "); every cited author appears in a known version"))
            if count_off:
                issues.append(("warn", "AUTHOR_COUNT", f"bib lists {len(named)} authors, verified record has "
                                                       f"{len(found_authors)}"))
            if missing and len(missing) <= len(named) // 2 + 1 and first_ok:
                issues.append(("warn", "AUTHOR_NAMES", f"surnames not in verified record: {', '.join(missing)}"))
    venue = best_venue(rec, info)
    tagged = [v for v in doi_venues if venue_tags(v)]
    if tagged and not venue_tags(venue):
        venue = tagged[0]  # e.g. "Computer Vision - ECCV 2022" rather than "Lecture Notes in Computer Science"
    bib_venue = ref.get("venue", "")
    t_bib, t_found = venue_tags(bib_venue), venue_tags(venue)
    cited_version = next((v for v in versions if t_bib & venue_tags(v["venue"])), None)
    if cited_version and not doi_year and not (t_bib & t_found):
        # A source reports the work at the cited venue (no DOI to settle it otherwise): compare with that version.
        venue, t_found = cited_version["venue"], venue_tags(cited_version["venue"])
    version_mismatch = bool(t_bib and t_found and not (t_bib & t_found)
                            and bool(t_bib & JOURNALS) != bool(t_found & JOURNALS))
    bib_is_preprint = bool(PREPRINT_RE.search(bib_venue + " " + ref.get("type", ""))) or \
        (bool(ref.get("arxiv")) and not t_bib)
    if version_mismatch:
        # Journal extension vs conference paper: different publications. Never "fix" one into the other.
        issues.append(("error", "VERSION_MISMATCH",
                       f"the citation names {bib_venue!r} but the verified record is {venue!r} "
                       f"({doi_year or rec.get('year', '')}). If you mean the "
                       f"{'journal' if t_bib & JOURNALS else 'conference'} version, add its DOI so it can be verified"))
    elif bib_is_preprint and venue and not PREPRINT_RE.search(venue):
        if doi_year:
            issues.append(("warn", "PUBLISHED_VERSION", f"cited as a preprint but published in {venue}"
                                                        + (f" (DOI {rec['doi']})" if rec.get("doi") else "")))
        else:
            # The venue version has no DOI, so it cannot be verified by identifier: citing the preprint is sound.
            year = next((v["year"] for v in versions if v["venue"] == venue and v["year"]), "")
            issues.append(("info", "PUBLISHED_VERSION_NO_DOI",
                           f"cited as a preprint; a version in {venue}{f' ({year})' if year else ''} is also "
                           "listed, without a DOI to verify it against"))
    elif bib_venue and venue and t_bib and t_found and not (t_bib & t_found):
        issues.append(("warn", "VENUE_MISMATCH", f"bib venue {bib_venue!r} vs verified {venue!r}"))
    bib_year = str(ref.get("year", "")).strip()[:4]
    year_source = ""
    if doi_year:
        # A verified DOI record dates the publication. It is the basis for a correction, but online
        # and issue dates can differ: the change is listed in changes.md for review.
        pub_year, year_source = doi_year, "doi"
        if bib_year and bib_year != pub_year and not version_mismatch:
            issues.append(("warn", "YEAR_MISMATCH", f"bib year {bib_year} vs {pub_year} in the DOI record"))
    else:
        # Without a DOI (OpenReview, most NeurIPS/ICLR/ICML papers) the databases usually date the
        # arXiv version, so the publication year cannot be confirmed here and is never changed.
        years = [int(y) for y in ((info.get("pub_date") or "")[:4], str(rec.get("year", ""))) if str(y).isdigit()]
        incomplete = any(c == "CHECK_SKIPPED" for _, c, _ in issues)
        earliest = min(years) if years else None
        pub_year = bib_year or str(earliest or "")
        # A venue version without a DOI (JMLR 2011, NeurIPS Datasets and Benchmarks 2021) carries its own year.
        venue_years = {int(v["year"]): v for v in versions if str(v.get("year", "")).isdigit()}
        if bib_year.isdigit() and int(bib_year) in venue_years:
            pass  # dated by a venue record (DBLP, Semantic Scholar, OpenAlex or the arXiv journal reference)
        elif bib_year.isdigit() and earliest and earliest <= int(bib_year) <= earliest + 1:
            issues.append(("info", "YEAR_UNCONFIRMED", f"no DOI record; first appeared {earliest}, cited as "
                                                       f"{bib_year} (plausible, not confirmed)"))
        elif bib_year.isdigit() and incomplete and (
                (earliest and earliest <= int(bib_year) <= earliest + 3)
                or any(abs(int(bib_year) - y) <= 1 for y in venue_years)):
            # A source that dates venue versions did not answer (rate limit): a journal year a little after the
            # preprint, or a year next to a listed version's, cannot be judged, so it is not called wrong.
            known = [f"first appeared {earliest}"] if earliest else []
            known += [f"{v['venue']} {y} ({v['source']})" for y, v in sorted(venue_years.items())]
            issues.append(("info", "YEAR_UNCONFIRMED", f"no DOI record and the venue evidence is incomplete; cited "
                                                       f"as {bib_year}, known: {'; '.join(known)} (not confirmed)"))
        elif bib_year and (earliest or venue_years) and not version_mismatch:
            known = [f"first appeared {earliest}"] if earliest else []
            known += [f"{v['venue']} {y} ({v['source']})" for y, v in sorted(venue_years.items())]
            issues.append(("warn", "YEAR_MISMATCH", f"bib year {bib_year}, but the known versions are dated: "
                                                    f"{'; '.join(known)}. No DOI record to confirm, so not changed "
                                                    "automatically"))
    if rec.get("doi") and not ref.get("doi") and not bib_is_preprint:
        issues.append(("info", "DOI_MISSING", f"DOI available: {rec['doi']}"))
    if ref.get("doi") and rec.get("doi") and ref["doi"] != rec["doi"] and \
            ref["doi"] not in (rec.get("alt_ids") or "") and not ref["doi"].startswith("10.48550/") and \
            not any(c == "BAD_DOI" for _, c, _ in issues):
        issues.append(("warn", "DOI_DIFFERENT", f"bib DOI {ref['doi']} vs verified {rec['doi']}"))
    if info.get("retracted"):
        issues.append(("error", "RETRACTED", "OpenAlex marks this work as retracted"))
    if info.get("withdrawn"):
        issues.append(("error", "WITHDRAWN", f"arXiv comment indicates withdrawal: {info.get('arxiv_comment', '')!r}. "
                                             f"Confirm at https://arxiv.org/abs/{rec.get('arxiv')}"))
    sev = {s for s, _, _ in issues}
    status = "error" if "error" in sev else "fix" if "warn" in sev else "ok"
    match = {k: rec.get(k, "") for k in ("title", "year", "authors", "venue", "doi", "arxiv", "s2_id", "openalex", "url")}
    match.update({"venue": venue or rec.get("venue", ""), "pub_year": pub_year, "year_source": year_source,
                  "authors": "; ".join(found_authors), "pub_types": info.get("pub_types", []),
                  "status_checked": info.get("status_checked", "")})
    return {"status": status, "issues": issues, "match": match}


def load_refs(path):
    if path.endswith(".bib"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return [ref_from_bib(e, path) for e in parse_bib(f.read())]
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def cmd_verify(a):
    global REFRESH
    REFRESH = a.refresh
    wait_out_rate_limits()
    DBLP_DOWN.clear()
    load_pack_venues(a.pack, a.session)
    refs = load_refs(a.refs)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    cache_path = a.cache or os.path.join(os.path.dirname(os.path.abspath(a.out)), "cache.json")
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = {k: tuple(v) for k, v in json.load(f).items()}
    results, seen = [], {}
    for n, ref in enumerate(refs, 1):
        log(f"[{n}/{len(refs)}] {ref.get('key')}: {(ref.get('title') or ref.get('raw') or '')[:70]}")
        try:
            r = check_ref(ref, cache)
        except Exception as e:
            r = {"status": "error", "issues": [("error", "LOOKUP_FAILED", f"{e}")], "match": None}
        if r.get("match"):
            pid = r["match"].get("doi") or r["match"].get("arxiv") or lit.norm_title(r["match"]["title"])
            if pid in seen:
                r["issues"].append(("warn", "DUPLICATE", f"same paper as key {seen[pid]!r}"))
                r["status"] = "error" if r["status"] == "error" else "fix"
            else:
                seen[pid] = ref.get("key")
        results.append({"key": ref.get("key"), "line": ref.get("line"), "cited": ref, **r,
                        "issues": [{"severity": s, "code": c, "detail": d} for s, c, d in r["issues"]]})
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    lit.write_jsonl(a.out, results)
    write_report_md(results, os.path.splitext(a.out)[0] + ".md", a.refs)
    counts = {s: sum(r["status"] == s for r in results) for s in ("ok", "fix", "error")}
    log(f"{len(results)} references: {counts['ok']} ok, {counts['fix']} to fix, {counts['error']} errors -> {a.out}")
    return 1 if counts["error"] else 0


def write_report_md(results, path, source):
    order = {"error": 0, "fix": 1, "ok": 2}
    skipped = sum(1 for r in results if any(i["code"] == "CHECK_SKIPPED" and "no OpenAlex record" not in i["detail"]
                                            for i in r["issues"]))
    lines = [f"# Citation check: {os.path.basename(source)}", "",
             f"Checked {time.strftime('%Y-%m-%d')}. {len(results)} references: "
             + ", ".join(f"{sum(r['status'] == s for r in results)} {s}" for s in ("error", "fix", "ok")) + ".", ""]
    if skipped:
        lines += [f"**Incomplete checks: {skipped} references** have CHECK_SKIPPED (usually Semantic Scholar rate "
                  "limits: author lists and venue cross-checks rest on OpenAlex, arXiv and doi.org only). Rerun "
                  "`verify` later or with S2_API_KEY to complete them; complete entries come from the cache.", ""]
    lines += ["| Status | Key | Issues | Verified as |", "|---|---|---|---|"]
    for r in sorted(results, key=lambda r: (order[r["status"]], str(r["key"]))):
        m = r.get("match") or {}
        issues = "<br>".join(f"**{i['code']}** {i['detail']}" for i in r["issues"]) or "none"
        verified = (f"{m.get('title', '')} ({m.get('venue') or 'preprint'} {m.get('pub_year') or m.get('year', '')})"
                    if m else "not verified")
        lines.append(f"| {r['status']} | `{r['key']}` | {issues.replace('|', '/')} | {verified.replace('|', '/')} |")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- bibtex

def protect_title(t):
    """Brace acronyms and camel-case words (ViT, ImageNet, BERT, FixMatch) so BibTeX styles keep their
    case. Ordinary title case, including hyphenated words like Semi-Supervised, is left alone."""
    out = []
    for tok in re.split(r"(\s+)", t):
        core = tok.strip(":,.;()?!")
        special = any(re.search(r"[a-z][A-Z]|[A-Z]{2}", part) for part in core.split("-"))
        if core and not tok.startswith("{") and special:
            tok = tok.replace(core, "{" + core + "}", 1)
        out.append(tok)
    return "".join(out)


def bib_escape(s):
    return re.sub(r"(?<!\\)([&%#_])", r"\\\1", s or "")


def format_entry(etype, key, fields):
    order = ["title", "author", "booktitle", "journal", "volume", "number", "pages", "year", "publisher",
             "doi", "eprint", "archiveprefix", "primaryclass", "url", "note"]
    keys = [k for k in order if fields.get(k)] + sorted(k for k in fields if k not in order and fields[k])
    body = ",\n".join(f"  {k} = {{{fields[k]}}}" for k in keys)
    return f"@{etype}{{{key},\n{body}\n}}\n"


def doi_bibtex(doi):
    body = lit.http_get(f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", host_gap=0.5,
                        headers={"Accept": "application/x-bibtex"}, raw=True)
    if not body:
        return None
    text = body.decode("utf-8", "replace")
    es = parse_bib(text)
    return es[0] if es else None


def ascii_dashes(s):
    return (s or "").replace(chr(0x2013), "--").replace(chr(0x2014), "---")  # en and em dash


def best_authors(r):
    """The user's own author field when it names the same people (keeps their formatting and full
    names), otherwise the verified list."""
    m, cited = r["match"], r["cited"]
    codes = {i["code"] for i in r["issues"]}
    orig = (cited.get("fields") or {}).get("author") or cited.get("authors") or ""
    named = [s for s, full in bib_authors(orig) if full != "others"]
    verified = [a.strip() for a in m["authors"].split(";") if a.strip()]
    if orig and named and not codes & {"FIRST_AUTHOR_MISMATCH", "AUTHOR_COUNT", "AUTHOR_NAMES"} and \
            not re.search(r"\band others\b", orig) and len(named) == len(verified):
        return orig, True
    return " and ".join(verified), False


def clean_entry(r):
    """Corrected BibTeX for one verified reference, keeping the user's key."""
    m, key = r["match"], r["key"]
    names, users_own = best_authors(r)
    tags = venue_tags(m.get("venue", ""))
    canon = sorted(tags & set(BOOKTITLE))
    published = m.get("venue") and not PREPRINT_RE.search(m["venue"])
    if m.get("doi") and published:
        e = doi_bibtex(m["doi"])
        if e:
            f = {k: ascii_dashes(v) for k, v in e["fields"].items() if k in
                 ("title", "booktitle", "journal", "volume", "number", "pages", "year", "publisher", "doi")}
            # Keep the publisher's title as is (accents, math, escapes); only protect capitals.
            f["title"] = protect_title(bib_escape(f.get("title") or m["title"]))
            # Publisher (Crossref) names are complete; S2 sometimes abbreviates given names.
            f["author"] = names if users_own or not e["fields"].get("author") else e["fields"]["author"]
            etype = e["type"]
            if etype in ("inbook", "incollection", "conference") and (canon or venue_tags(f.get("booktitle", ""))):
                # Conference papers published as book chapters (Springer LNCS for ECCV and others).
                # The publisher's verified booktitle is kept; only the entry type is corrected.
                etype = "inproceedings"
            return format_entry(etype, key, f), "doi.org"
    if published:
        tag = sorted(tags & set(BOOKTITLE))[0] if tags & set(BOOKTITLE) else None
        is_journal = tag in ("TMLR", "JMLR") or "JournalArticle" in (m.get("pub_types") or []) and not tag
        f = {"title": protect_title(bib_escape(m["title"])), "author": names,
             "year": m.get("pub_year") or m.get("year", "")}
        f["journal" if is_journal else "booktitle"] = BOOKTITLE.get(tag, bib_escape(m["venue"]))
        if m.get("doi"):
            f["doi"] = m["doi"]
        return format_entry("article" if is_journal else "inproceedings", key, f), "metadata (S2/OpenAlex)"
    if m.get("arxiv"):
        f = {"title": protect_title(bib_escape(m["title"])), "author": names, "year": m.get("year", ""),
             "journal": f"arXiv preprint arXiv:{m['arxiv']}", "eprint": m["arxiv"], "archiveprefix": "arXiv"}
        return format_entry("article", key, f), "arXiv"
    f = {"title": protect_title(bib_escape(m["title"])), "author": names, "year": m.get("year", "")}
    if m.get("doi"):
        f["doi"] = m["doi"]
    return format_entry("misc", key, f), "metadata (S2/OpenAlex)"


# Codes that mean the cited work or version is not established: such entries are never edited.
BLOCKING = {"NOT_FOUND", "LOOKUP_FAILED", "NO_IDENTIFIER", "AMBIGUOUS_MATCH", "VERSION_MISMATCH",
            "BAD_IDENTIFIER", "IDENTITY_WEAK", "NOT_A_PAPER", "URL_BROKEN"}
VENUE_FIELDS = ("booktitle", "journal", "journaltitle", "eventtitle")


def blocked(r):
    codes = {i["code"] for i in r["issues"]}
    title_error = any(i["code"] == "TITLE_MISMATCH" and i["severity"] == "error" for i in r["issues"])
    return (not r.get("match")) or title_error or bool(codes & BLOCKING)


def field_patch(r, cand):
    """Minimal edits to the user's entry: (new_type, new_fields, [(field, old, new, reason)])."""
    codes = {i["code"] for i in r["issues"]}
    orig = r["cited"].get("fields") or {}
    new, changes, etype = dict(orig), [], r["cited"].get("type", "misc")
    g = cand["fields"]

    def setf(k, v, why):
        if v and new.get(k, "") != v:
            changes.append((k, new.get(k, ""), v, why))
            new[k] = v

    if codes & {"FIRST_AUTHOR_MISMATCH", "AUTHOR_COUNT", "AUTHOR_NAMES"}:
        setf("author", g.get("author"), "author list differs from the verified record")
    if "TITLE_MISMATCH" in codes:
        setf("title", g.get("title"), "title differs from the verified record")
    if "YEAR_MISMATCH" in codes and r["match"].get("year_source") == "doi":
        setf("date" if "date" in orig and "year" not in orig else "year", g.get("year"), "year from the DOI record")
    if codes & {"DOI_MISSING", "DOI_DIFFERENT", "BAD_DOI"}:
        if g.get("doi"):
            setf("doi", g["doi"], "verified DOI")
        elif "BAD_DOI" in codes and "doi" in new:
            changes.append(("doi", new.pop("doi"), "", "cited DOI is wrong and no verified DOI exists"))
    venue_field = next((k for k in VENUE_FIELDS if k in orig), None)
    if "VENUE_MISMATCH" in codes and venue_field:
        setf(venue_field, g.get("booktitle") or g.get("journal"), "venue differs from the verified record")
    if "PUBLISHED_VERSION" in codes:
        if cand["type"] != etype:
            changes.append(("(entry type)", etype, cand["type"], "published version"))
            etype = cand["type"]
        target = "journal" if etype == "article" else "booktitle"
        for k in VENUE_FIELDS:  # drop "arXiv preprint ..." venue fields
            if k in new and k != target and PREPRINT_RE.search(new[k]):
                changes.append((k, new.pop(k), "", "replaced by the published venue"))
        setf(target, g.get(target) or g.get("booktitle") or g.get("journal"), "published version")
        for k in ("volume", "number", "pages", "publisher", "doi"):
            if g.get(k) and not new.get(k):
                setf(k, g[k], "published version")
        if r["match"].get("year_source") == "doi":
            setf("year", g.get("year"), "year of the published version (DOI record)")
    return etype, new, changes


def cmd_bibtex(a):
    load_pack_venues(a.pack, a.session)
    with open(a.report, encoding="utf-8") as f:
        results = [json.loads(l) for l in f if l.strip()]
    out_dir = os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)

    # 1. candidate.bib: complete regenerated entries, for reference only.
    cands, cand_text = {}, []
    for r in results:
        if blocked(r):
            continue
        try:
            text, src = clean_entry(r)
            cands[r["key"]] = {**parse_bib(text)[0], "src": src}
            cand_text.append(text)
        except Exception as e:
            log(f"  {r['key']}: no candidate entry ({e})")
    with open(os.path.join(out_dir, "candidate.bib"), "w", encoding="utf-8") as f:
        f.write(f"% Regenerated entries for reference only (citation-check, {time.strftime('%Y-%m-%d')}).\n"
                "% The reviewed bibliography is the patched original, not this file.\n\n" + "\n".join(cand_text))

    # 2. Patch each original .bib in place: only changed entries are rewritten.
    by_source, all_changes, needs_user = {}, [], []
    for r in results:
        src = r["cited"].get("source")
        if src and r["cited"].get("span"):
            by_source.setdefault(src, []).append(r)
        codes = {i["code"] for i in r["issues"]}
        if (blocked(r) and "NOT_A_PAPER" not in codes) or \
                codes & {"RETRACTED", "WITHDRAWN", "DUPLICATE", "FIRST_AUTHOR_MISMATCH"}:
            needs_user.append(r)
    if not by_source:
        log("  references did not come from a .bib file: only candidate.bib was written")
    outputs, validation = [], []
    for src, rs in by_source.items():
        with open(src, encoding="utf-8", errors="replace") as f:
            original = f.read()
        text = original
        for r in sorted(rs, key=lambda r: -r["cited"]["span"][0]):
            if blocked(r) or r["key"] not in cands:
                continue
            etype, fields, changes = field_patch(r, cands[r["key"]])
            if not changes:
                continue
            s, e = r["cited"]["span"]
            if etype == r["cited"].get("type") and all(old == "" for _, old, _, _ in changes):
                # Only new fields: insert them before the closing brace, keeping the entry's own layout.
                body = text[s:e]
                close = len(body.rstrip()) - 1
                head = body[:close].rstrip().rstrip(",")
                extra = "".join(f",\n  {fld} = {{{new}}}" for fld, _, new, _ in changes)
                text = text[:s] + head + extra + "\n" + body[close:] + text[e:]
            else:
                text = text[:s] + format_entry(etype, r["key"], fields).rstrip("\n") + text[e:]
            ev = cands[r["key"]]["src"] + (f", DOI {r['match']['doi']}" if r["match"].get("doi") else "") + \
                (f", arXiv {r['match']['arxiv']}" if r["match"].get("arxiv") else "")
            all_changes += [(r["key"], fld, old, new, why, ev) for fld, old, new, why in changes]
        target = a.out if len(by_source) == 1 else os.path.join(out_dir, "clean-" + os.path.basename(src))
        with open(target, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        outputs.append(target)
        # Validation: same keys in the same multiplicity; everything else untouched by construction.
        k_before = sorted(e["key"] for e in parse_bib(original))
        k_after = sorted(e["key"] for e in parse_bib(text))
        validation.append(f"{os.path.basename(src)} -> {os.path.basename(target)}: "
                          + ("key inventory unchanged" if k_before == k_after else
                             f"KEY INVENTORY CHANGED: before {len(k_before)}, after {len(k_after)}"))

    # 3. changes.md: every field change with its reason and evidence, then what needs the user.
    lines = [f"# Bibliography changes ({time.strftime('%Y-%m-%d')})", "",
             "Only the fields below were changed. All other entries, fields, comments and @string "
             "definitions are byte-for-byte as in the original.", "", "## Validation"] + \
            [f"- {v}" for v in validation] + ["", "## Field changes", "",
                                              "| Key | Field | Original | New | Reason | Evidence |", "|---|---|---|---|---|---|"]
    for key, fld, old, new, why, ev in all_changes:
        cell = lambda s: (s or "(none)").replace("|", "/").replace("\n", " ")[:160]
        lines.append(f"| `{key}` | {fld} | {cell(old)} | {cell(new)} | {why} | {ev} |")
    if not all_changes:
        lines.append("| (none) | | | | | |")
    lines += ["", "## Not changed: needs your decision", ""]
    for r in needs_user:
        issue_txt = "; ".join(f"{i['code']}: {i['detail']}" for i in r["issues"] if i["severity"] != "info")
        lines.append(f"- `{r['key']}`: {issue_txt or 'see report.md'}")
    if not needs_user:
        lines.append("- nothing")
    with open(os.path.join(out_dir, "changes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    for v in validation:
        log(f"  {v}")
    log(f"{len(all_changes)} field changes in {len({c[0] for c in all_changes})} entries; "
        f"{len(needs_user)} entries need the user. Wrote {', '.join(outputs) or '(no patched file)'}, "
        f"changes.md, candidate.bib")
    return 0


# ---------------------------------------------------------------- texcheck

CITE_CMD = re.compile(r"\\([A-Za-z]*cite[A-Za-z]*)\*?")
OPT_OR_ARG = re.compile(r"\s*(?:\[[^\]]*\]|\([^)]*\))")


def iter_cites(flat):
    """Yield (start, end, keys) for every citation command, including biblatex multicites such as
    \\cites[pre][post]{a}{b}, \\textcites{a}{b} and \\autocites(pre)(post){a}{b}."""
    for m in CITE_CMD.finditer(flat):
        name, i, keys = m.group(1), m.end(), []
        multi = name.endswith("cites") and name != "nocites"
        while True:
            while True:  # optional [..] or (..) arguments before each key group
                o = OPT_OR_ARG.match(flat, i)
                if not o:
                    break
                i = o.end()
            g = re.match(r"\s*\{([^}]*)\}", flat[i:])
            if not g:
                break
            keys += [k.strip() for k in g.group(1).split(",") if k.strip()]
            i += g.end()
            if not multi:
                break
        if keys:
            yield m.start(), i, keys


def strip_comments(tex):
    return re.sub(r"(?<!\\)%.*", "", tex)


def collect_tex(path, seen=None):
    """Main file plus \\input / \\include files, comments removed. Returns [(file, text)]."""
    seen = seen or set()
    path = os.path.abspath(path if os.path.exists(path) else path + ".tex")
    if path in seen or not os.path.exists(path):
        return []
    seen.add(path)
    with open(path, encoding="utf-8", errors="replace") as f:
        text = strip_comments(f.read())
    out = [(path, text)]
    for m in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", text):
        out += collect_tex(os.path.join(os.path.dirname(path), m.group(1)), seen)
    return out


def cmd_texcheck(a):
    files = collect_tex(a.tex)
    if not files:
        sys.exit(f"cannot read {a.tex}")
    bibs = list(a.bib or [])
    if not bibs:
        for path, text in files:
            for m in re.finditer(r"\\(?:bibliography|addbibresource|addglobalbib)(?:\[[^\]]*\])?\{([^}]+)\}", text):
                for b in m.group(1).split(","):
                    b = b.strip()
                    bibs.append(os.path.join(os.path.dirname(path), b if b.endswith(".bib") else b + ".bib"))
    entries = []
    bibs = list(dict.fromkeys(os.path.abspath(b) for b in bibs))  # the same file loaded twice is not a duplicate
    for b in bibs:
        if os.path.exists(b):
            with open(b, encoding="utf-8", errors="replace") as f:
                entries += parse_bib(f.read())
        else:
            log(f"  bibliography file not found: {b}")
    bib_keys = {}
    for e in entries:
        bib_keys.setdefault(e["key"], []).append(e)
    cited, contexts = {}, []
    for path, text in files:
        # Positions refer to the comment-stripped text, which keeps the original line breaks,
        # so line numbers match the source file.
        b = text.find("\\begin{document}")
        body = b + len("\\begin{document}") if b >= 0 else 0
        for c_start, c_end, keys in iter_cites(text):
            if c_start < body:
                continue
            blank = text.rfind("\n\n", 0, c_start)
            p_start = max(blank + 2 if blank >= 0 else 0, body)
            p_end_m = re.search(r"\n\s*\n", text[c_end:])
            p_end = c_end + (p_end_m.start() if p_end_m else len(text) - c_end)
            paragraph = re.sub(r"\s+", " ", text[p_start:p_end]).strip()
            flat_before = re.sub(r"\s+", " ", text[p_start:c_start])
            flat_after = re.sub(r"\s+", " ", text[c_start:p_end])
            s_start = max(flat_before.rfind(". "), -1) + 1
            s_end_m = re.search(r"\.(\s|$)", flat_after[len(re.sub(r"\s+", " ", text[c_start:c_end])):])
            sentence = (flat_before[s_start:] + (flat_after[:len(re.sub(r"\s+", " ", text[c_start:c_end])) + s_end_m.end()]
                                                 if s_end_m else flat_after)).strip()
            line = text.count("\n", 0, c_start) + 1
            for k in keys:
                cited.setdefault(k, 0)
                cited[k] += 1
                contexts.append({"key": k, "file": os.path.relpath(path), "line": line,
                                 "sentence": sentence[:800], "paragraph": paragraph[:3000]})
    missing = sorted(k for k in cited if k not in bib_keys and k != "*")
    unused = sorted(k for k in bib_keys if k not in cited) if "*" not in cited else []
    dup_keys = sorted(k for k, v in bib_keys.items() if len(v) > 1)
    by_title = {}
    for e in entries:
        t = lit.norm_title(delatex(e["fields"].get("title", "")))
        if len(t) > 20:
            by_title.setdefault(t, set()).add(e["key"])
    same_paper = [sorted(v) for v in by_title.values() if len(v) > 1]
    result = {"tex_files": [os.path.basename(p) for p, _ in files], "bib_files": bibs,
              "cited_keys": len(cited), "bib_entries": len(entries), "missing_in_bib": missing,
              "unused_in_bib": unused, "duplicate_keys": dup_keys, "same_title_different_keys": same_paper}
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if a.contexts:
        lit.write_jsonl(a.contexts, contexts)
        log(f"wrote {len(contexts)} citation contexts to {a.contexts}")
    return 1 if missing or dup_keys else 0


# ---------------------------------------------------------------- CLI

def add_parsers(sub):
    import argparse
    top = sub.add_parser("cite", help="citation check: extract, verify, bibtex, texcheck",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cs = top.add_subparsers(dest="cite_cmd", metavar="<subcommand>")
    cs.required = True
    venues = argparse.ArgumentParser(add_help=False)
    venues.add_argument("--pack", help="domain pack (name under packs/ or a folder) whose venues.json adds venues; "
                                       "default: the session's pack, if any")
    venues.add_argument("--session", help="session folder (default: the nearest .researchrsi/ (or an older .labcrew/ or .gs/) above the working directory)")
    e = cs.add_parser("extract", help="read references from .bib, .tex (thebibliography) or refs.jsonl")
    e.add_argument("inputs", nargs="+")
    e.add_argument("--out", required=True)
    e.set_defaults(fn=cmd_extract)
    v = cs.add_parser("verify", parents=[venues], help="verify references; exit 1 if any reference has an error")
    v.add_argument("refs", help="refs.jsonl from extract, or a .bib file directly")
    v.add_argument("--out", required=True, help="report.jsonl (report.md is written next to it)")
    v.add_argument("--cache", help="lookup cache (default: cache.json next to --out)")
    v.add_argument("--refresh", action="store_true", help="ignore the cache and look everything up again")
    v.set_defaults(fn=cmd_verify)
    b = cs.add_parser("bibtex", parents=[venues], help="write a corrected .bib from a verify report")
    b.add_argument("report")
    b.add_argument("--out", required=True, help="patched copy of the original .bib (changes.md and "
                                                 "candidate.bib are written next to it)")
    b.set_defaults(fn=cmd_bibtex)
    t = cs.add_parser("texcheck", help="cross-check \\cite keys against the bibliography")
    t.add_argument("tex")
    t.add_argument("--bib", action="append", help="bib file(s); default: from \\bibliography / \\addbibresource")
    t.add_argument("--contexts", help="write each citation's sentence to this JSONL (for claim checks)")
    t.set_defaults(fn=cmd_texcheck)
