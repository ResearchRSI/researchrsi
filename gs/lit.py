"""Literature search: `researchrsi lit ...` over OpenAlex, Semantic Scholar and arXiv. Standard library only.

Subcommands
  search   query OpenAlex, Semantic Scholar (bulk or relevance) and/or arXiv; write normalized JSONL
  chase    backward (references) and/or forward (citations) chasing from one paper
  lookup   verify that a paper exists and print its canonical metadata (exit 1 if any is unverified)
  merge    merge JSONL/CSV files, deduplicate across sources, write records.csv and records.jsonl
  recall   check which seed papers a records file contains

Files
  <out>.jsonl     one record per line with the fields in FIELDS (key, title, year, authors, venue, doi, arxiv,
                  s2_id, openalex, citations, url, sources, found_by, alt_ids, abstract)
  <out>.run.json  the run log of a search or chase: arguments, the query sent to each source, totals reported,
                  caps and failures. It never holds keys. novelty-check reads it to judge coverage.

Exit codes of search and chase: 0 every source answered, 2 some failed (partial results), 1 all failed.

Other modules call this one in-process: `search_records()`, `resolve()`, `dedup()`, `read_any()`, `write_jsonl()`.
Optional environment variables (see gs/lit_http.py): S2_API_KEY, RESEARCHRSI_MAILTO (or OPENALEX_MAILTO).
"""
import csv
import difflib
import json
import os
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET

from . import lit_http as H
from .lit_http import RateLimited  # noqa: F401  (re-exported for callers)

S2_FIELDS = "title,year,authors,venue,externalIds,citationCount,abstract,url,publicationDate"
OA_SELECT = ("id,doi,display_name,publication_year,publication_date,cited_by_count,ids,"
             "primary_location,authorships,abstract_inverted_index,type")
FIELDS = ["key", "title", "year", "authors", "venue", "doi", "arxiv", "s2_id", "openalex",
          "citations", "url", "sources", "found_by", "alt_ids", "abstract"]
SOURCES = ("openalex", "s2", "arxiv")

log = H.log
STATS = {}         # filled by the search functions for the current source, written to the run log
LAST_ERRORS = []   # lookup failures (network, rate limit) during the most recent resolve()

# ACM's prefix for Digital Library records without a registered DOI: such "DOIs" never resolve at doi.org.
PLACEHOLDER_DOI_PREFIXES = ("10.5555/",)
PREPRINT_SERVER_RE = re.compile(r"arxiv|corr\b|preprint|biorxiv|medrxiv|ssrn|research square", re.I)
# Hosts of copies (institutional repositories, archives, aggregators): a record there is not a publication venue.
REPOSITORY_RE = re.compile(r"repositor|research portal|\borbi\b|\bhal\b|archive ouverte|zenodo|figshare|eprints?\b|"
                           r"dspace|scholarworks|digital commons|\bosf\b|research ?gate|europe pmc|pubmed central|"
                           r"citeseer|institutional|open archive|university library|kitopen|\bopus\b", re.I)


def split_joined(name):
    """One author entry that holds several full names ("Ron Cole, Mark Fanty", as dataset registries record their
    creators) split into those names. A surname-first name ("Cole, Ron") is one name and is left as it is."""
    parts = [x.strip() for x in (name or "").split(",")]
    if len(parts) > 1 and all(len(x.split()) >= 2 for x in parts):
        return parts
    return [name] if name else []


def is_placeholder_doi(doi):
    return norm_doi(doi).startswith(PLACEHOLDER_DOI_PREFIXES)


def is_repository(name, source_type=""):
    """A repository or archive host (OpenAlex source type 'repository', or a known name), not a journal or
    proceedings. Preprint servers count as repositories here too."""
    return source_type == "repository" or bool(name and (REPOSITORY_RE.search(name) or PREPRINT_SERVER_RE.search(name)))


class LitError(ValueError):
    """A request that cannot be run as given (bad combination of options)."""


def s2_get(path, params):
    return H.s2_get(path, params)


def oa_get(path, params):
    return H.oa_get(path, params)


def http_get(url, **kw):
    return H.http_get(url, **kw)


# ---------------------------------------------------------------- normalization

def norm_title(t):
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def norm_doi(d):
    if not d:
        return ""
    d = d.strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    return d.removeprefix("doi:")


def norm_arxiv(a):
    if not a:
        return ""
    a = a.strip().lower()
    a = re.sub(r"^(https?://)?arxiv\.org/(abs|pdf)/", "", a).removeprefix("arxiv:")
    a = re.sub(r"\.pdf$", "", a)
    return re.sub(r"v\d+$", "", a)


def arxiv_from_doi(doi):
    m = re.match(r"10\.48550/arxiv\.(.+)", doi or "")
    return m.group(1) if m else ""


def record(**kw):
    r = {f: "" for f in FIELDS}
    r.update({k: v for k, v in kw.items() if v not in (None, "")})
    r["doi"] = norm_doi(r["doi"])
    r["arxiv"] = norm_arxiv(r["arxiv"]) or arxiv_from_doi(r["doi"])
    if r["doi"].startswith("10.48550/arxiv."):
        r["doi"] = ""  # arXiv's own DOI is just the preprint again; keep the arxiv id instead
    if r["doi"].startswith(PLACEHOLDER_DOI_PREFIXES):
        r["doi"] = ""  # a placeholder, not a registered DOI: the record is identified by its other fields
    r["title"] = re.sub(r"\s+", " ", str(r["title"])).strip()
    r["year"] = str(r["year"]) if r["year"] else ""
    r["citations"] = int(r["citations"]) if str(r["citations"]).isdigit() else ""
    r["key"] = (f"doi:{r['doi']}" if r["doi"] else f"arxiv:{r['arxiv']}" if r["arxiv"]
                else f"s2:{r['s2_id']}" if r["s2_id"] else f"title:{norm_title(r['title'])[:80]}")
    return r


def from_s2(p, found_by):
    if not p or not p.get("title"):
        return None
    ext = p.get("externalIds") or {}
    return record(
        title=p.get("title"), year=p.get("year"),
        authors="; ".join(a.get("name", "") for a in (p.get("authors") or [])),
        venue=p.get("venue"), doi=ext.get("DOI"), arxiv=ext.get("ArXiv"),
        s2_id=p.get("paperId"), citations=p.get("citationCount"),
        url=p.get("url"), abstract=p.get("abstract"), sources="s2", found_by=found_by)


def oa_abstract(inv):
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def from_oa(w, found_by):
    if not w or not w.get("display_name"):
        return None
    ids = w.get("ids") or {}
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    landing = loc.get("landing_page_url") or ""
    arx = ids.get("arxiv") or (landing if "arxiv.org" in landing else "")
    venue = src.get("display_name") or ""
    if is_repository(venue, src.get("type") or "") and not PREPRINT_SERVER_RE.search(venue):
        venue = ""  # an institutional repository copy (ORBi, a university research portal, HAL) is not a venue
    return record(
        title=w.get("display_name"), year=w.get("publication_year"),
        authors="; ".join(n for a in (w.get("authorships") or [])
                          for n in split_joined((a.get("author") or {}).get("display_name", ""))),
        venue=venue, doi=w.get("doi"), arxiv=arx,
        openalex=(w.get("id") or "").rsplit("/", 1)[-1], citations=w.get("cited_by_count"),
        url=landing or w.get("doi") or w.get("id"),
        abstract=oa_abstract(w.get("abstract_inverted_index")), sources="openalex",
        found_by=found_by)


ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
OPENSEARCH_TOTAL = "{http://a9.com/-/spec/opensearch/1.1/}totalResults"


def from_arxiv_entry(e, found_by):
    aid = e.findtext("a:id", "", ATOM).rsplit("/abs/", 1)[-1]
    return record(
        title=e.findtext("a:title", "", ATOM), year=e.findtext("a:published", "", ATOM)[:4],
        authors="; ".join(a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)),
        venue=e.findtext("arxiv:journal_ref", "", ATOM) or "arXiv",
        doi=e.findtext("arxiv:doi", "", ATOM), arxiv=aid, url=f"https://arxiv.org/abs/{norm_arxiv(aid)}",
        abstract=re.sub(r"\s+", " ", e.findtext("a:summary", "", ATOM)).strip(),
        sources="arxiv", found_by=found_by)


def arxiv_xml(params):
    body = H.arxiv_get(params)
    if body is None:
        raise RuntimeError("arXiv API returned no document")
    return ET.fromstring(body)


# ---------------------------------------------------------------- query building

def parse_blocks(blocks):
    """Each block is 'term1 | term2 | ...' (OR). Blocks are ANDed together."""
    return [[t.strip().strip('"') for t in b.split("|") if t.strip()] for b in blocks]


def q_openalex(blocks, exclude=(), field="title_abstract"):  # field is applied by the filter name
    q = " AND ".join("(" + " OR ".join(f'"{t}"' for t in b) + ")" for b in blocks)
    return q + (" NOT (" + " OR ".join(f'"{t}"' for t in exclude) + ")" if exclude else "")


def q_s2_bulk(blocks, exclude=(), field="title_abstract"):  # title-only is filtered after download
    q = " + ".join("(" + " | ".join(f'"{t}"' for t in b) + ")" for b in blocks)
    return q + "".join(f' + -"{t}"' for t in exclude)


def q_arxiv(blocks, exclude=(), field="title_abstract"):
    def term(t, title_only=False):
        t = f'"{t}"' if " " in t or "-" in t else t
        return f"ti:{t}" if title_only else f"ti:{t} OR abs:{t}"
    q = " AND ".join("(" + " OR ".join(term(t, field == "title") for t in b) + ")" for b in blocks)
    return q + (" ANDNOT (" + " OR ".join(term(t) for t in exclude) + ")" if exclude else "")


def title_matches(title, blocks):
    """Every block has a term in the title (case-insensitive, punctuation-insensitive)."""
    t = " " + re.sub(r"[^a-z0-9]+", " ", (title or "").lower()) + " "
    return all(any(" " + re.sub(r"[^a-z0-9]+", " ", x.lower()).strip() + " " in t for x in b) for b in blocks)


# ---------------------------------------------------------------- search

def search_openalex(query, raw, a):
    field = "title.search" if a.get("field") == "title" else "title_and_abstract.search"
    flt = [f"{field}:{query}"] if not raw else []
    if a.get("from_year"):
        flt.append(f"from_publication_date:{a['from_year']}-01-01")
    if a.get("to_year"):
        flt.append(f"to_publication_date:{a['to_year']}-12-31")
    params = {"select": OA_SELECT, "per-page": 200, "cursor": "*"}
    if raw:
        params["search"] = query
    if flt:
        params["filter"] = ",".join(flt)
    if a["sort"] == "citations":
        params["sort"] = "cited_by_count:desc"
    elif a["sort"] == "recent":
        params["sort"] = "publication_date:desc"
    out = []
    while len(out) < a["limit"]:
        d = oa_get("/works", params)
        if not d:
            break
        if not out:
            STATS["reported_total"] = d["meta"]["count"]
            log(f"  openalex: {d['meta']['count']} total matches")
        out += [r for r in (from_oa(w, f"openalex:{query}") for w in d["results"]) if r]
        params["cursor"] = d["meta"].get("next_cursor")
        if not params["cursor"] or not d["results"]:
            break
    return out[:a["limit"]]


def search_s2(query, raw, a):
    fy, ty = a.get("from_year"), a.get("to_year")
    years = f"{fy or ''}-{ty or ''}" if (fy or ty) else None
    out = []
    if a["sort"] == "relevance" and os.environ.get("S2_API_KEY"):
        STATS["mode"] = "relevance search"
        params = {"query": query, "fields": S2_FIELDS, "limit": 100, "offset": 0}
        if years:
            params["year"] = years
        while len(out) < min(a["limit"], 1000):
            d = s2_get("/paper/search", params)
            if not d or not d.get("data"):
                break
            if not out and "total" in d:
                STATS["reported_total"] = d["total"]
                log(f"  s2: {d['total']} total matches")
            out += [r for r in (from_s2(p, f"s2:{query}") for p in d["data"]) if r]
            if "next" not in d:
                break
            params["offset"] = d["next"]
        if a["limit"] > 1000 and STATS.get("reported_total", 0) > 1000:
            # The relevance endpoint never returns more than 1000; --limit cannot lift that.
            STATS["capped_at_endpoint"] = 1000
            STATS["note"] = "relevance search returns at most 1000 records: use --sort citations or recent (bulk)"
        return out[:a["limit"]]
    # Bulk endpoint: boolean syntax, up to 1000 per page, not relevance-ranked.
    STATS["mode"] = "bulk search" + (" (UNRANKED: relevance needs S2_API_KEY)" if a["sort"] == "relevance" else "")
    params = {"query": query, "fields": S2_FIELDS}
    if years:
        params["year"] = years
    if a["sort"] == "citations":
        params["sort"] = "citationCount:desc"
    elif a["sort"] == "recent":
        params["sort"] = "publicationDate:desc"
    while len(out) < a["limit"]:
        d = s2_get("/paper/search/bulk", params)
        if not d:
            break
        if not out:
            STATS["reported_total"] = d.get("total")
            log(f"  s2: {d.get('total', '?')} total matches")
        out += [r for r in (from_s2(p, f"s2:{query}") for p in d.get("data") or []) if r]
        if not d.get("token"):
            break
        params["token"] = d["token"]
    return out[:a["limit"]]


def search_arxiv(query, raw, a):
    sort = {"recent": "submittedDate", "relevance": "relevance"}.get(a["sort"], "relevance")
    out, start = [], 0
    fy, ty = a.get("from_year"), a.get("to_year")
    while len(out) < a["limit"]:
        n = min(200, a["limit"] - len(out))
        root = arxiv_xml({"search_query": query, "start": start, "max_results": n,
                          "sortBy": sort, "sortOrder": "descending"})
        if start == 0:
            STATS["reported_total"] = int(root.findtext(OPENSEARCH_TOTAL) or 0)
            STATS["note"] = "reported_total covers all years; year filter applied after download"
            log(f"  arxiv: {root.findtext(OPENSEARCH_TOTAL)} total matches")
        entries = root.findall("a:entry", ATOM)
        if not entries:
            break
        for e in entries:
            r = from_arxiv_entry(e, f"arxiv:{query}")
            y = int(r["year"] or 0)
            if (fy and y < fy) or (ty and y > ty):
                continue
            out.append(r)
        start += n
    return out[:a["limit"]]


SEARCHERS = {"openalex": (search_openalex, q_openalex),
             "s2": (search_s2, q_s2_bulk),
             "arxiv": (search_arxiv, q_arxiv)}


def search_records(block=None, query=None, exclude=None, field="title_abstract", source="all",
                   from_year=None, to_year=None, sort="relevance", limit=200):
    """Run one search over the chosen sources. Returns (records, run-log entries, one per source).

    `block` is a list of 'a | b | c' strings (OR inside, AND across); `query` is passed unchanged to a single
    source. A failing source is recorded in its entry and never loses the others.
    """
    if not block and not query:
        raise LitError("give --block (repeatable) or --query")
    blocks = parse_blocks(block) if block else None
    excl = parse_blocks([exclude])[0] if exclude else []
    if excl and not blocks:
        raise LitError("--exclude works with --block (with --query, write the exclusion in the source's own syntax)")
    sources = list(SEARCHERS) if source == "all" else [s.strip() for s in source.split(",") if s.strip()]
    unknown = [s for s in sources if s not in SEARCHERS]
    if unknown:
        raise LitError(f"unknown source(s) {unknown}: use {', '.join(SOURCES)}, a comma list, or all")
    if query and len(sources) > 1:
        raise LitError("--query is passed unchanged, so each source needs its own syntax: use one --source, "
                       "or use --block")
    a = {"field": field, "from_year": from_year, "to_year": to_year, "sort": sort, "limit": limit}
    results, entries = [], []
    for s in sources:
        fn, build = SEARCHERS[s]
        q = build(blocks, excl, field) if blocks else query
        log(f"[{s}] {q}")
        STATS.clear()
        entry = {"source": s, "query_sent": q}
        try:
            got = fn(q, not blocks, a)
            capped = len(got) >= limit or STATS.get("capped_at_endpoint")
            if blocks and field == "title" and s == "s2":
                n0 = len(got)
                got = [r for r in got if title_matches(r.get("title"), blocks)]
                STATS["title_filter"] = f"{n0} downloaded, {len(got)} with every block in the title"
            entry.update(status="ok", retrieved=len(got))
            if capped:
                entry["capped_at_limit"] = True
            log(f"  {s}: kept {len(got)}")
            results += got
        except Exception as e:  # one failing source must not lose the others
            entry.update(status="failed", error=str(e), retrieved=0)
            log(f"  {s} FAILED: {e}")
        entries.append({**entry, **STATS})
    return results, entries


def write_run_log(out, command, args, entries, n_written):
    """Sidecar <out>.run.json: what was sent, what came back, what failed. Never holds keys.
    Returns the exit code: 0 all sources ok, 2 some failed (partial results), 1 all failed."""
    run = {"run_id": os.path.splitext(os.path.basename(out))[0],
           "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "command": command, "args": args,
           "s2_api_key_set": bool(os.environ.get("S2_API_KEY")),
           "sources": entries, "records_written": n_written}
    path = os.path.splitext(out)[0] + ".run.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(run, f, ensure_ascii=False, indent=1)
    failed = [e["source"] for e in entries if e["status"] != "ok"]
    log(f"run log: {path}" + (f"  FAILED SOURCES: {', '.join(failed)}" if failed else ""))
    if failed:
        return 1 if len(failed) == len(entries) else 2
    return 0


SEARCH_ARGS = ("block", "exclude", "field", "query", "source", "from_year", "to_year", "sort", "limit")


def run_search(out, **kw):
    """search_records() plus the JSONL and its run log at `out`. Returns the exit code (0, 2 or 1)."""
    results, entries = search_records(**kw)
    write_jsonl(out, results)
    log(f"wrote {len(results)} records to {out}")
    args = {k: kw.get(k) for k in SEARCH_ARGS}
    args["out"] = out
    return write_run_log(out, "search", args, entries, len(results))


def cmd_search(a):
    try:
        return run_search(a.out, **{k: getattr(a, k) for k in SEARCH_ARGS})
    except LitError as e:
        sys.exit(f"researchrsi lit search: {e}")


# ---------------------------------------------------------------- resolve / lookup

def id_kind(s):
    s = s.strip()
    if re.match(r"^(https?://)?(dx\.)?doi\.org/|^10\.\d{4,}/", s, re.I):
        return "doi", norm_doi(s)
    if re.match(r"^(arxiv:)?\d{4}\.\d{4,5}(v\d+)?$|arxiv\.org/(abs|pdf)/", s, re.I):
        return "arxiv", norm_arxiv(s)
    if re.match(r"^(https://openalex\.org/)?W\d+$", s):
        return "openalex", s.rsplit("/", 1)[-1]
    if re.match(r"^[0-9a-f]{40}$", s):
        return "s2", s
    return "title", s


# Article-type labels some records put in front of the title ("Technical Note: Selecting a classification method
# ...", Machine Learning 1993). They do not name a different work, unlike "Erratum:", "Correction:" or "Reply to:",
# which are not stripped.
TITLE_LABEL_RE = re.compile(r"^\s*(technical note|research note|short note|short paper|brief communication|"
                            r"letter|research article|original article|regular article)\s*[:.\-]\s*", re.I)


OTHER_WORK_RE = re.compile(r"^\s*(erratum|errata|correction|corrigendum|retraction|retracted|addendum|"
                           r"reply|response|comment|comments|rejoinder|discussion)\b", re.I)


def title_score(a, b):
    a2, b2 = TITLE_LABEL_RE.sub("", a or ""), TITLE_LABEL_RE.sub("", b or "")
    score = max(difflib.SequenceMatcher(None, norm_title(x), norm_title(y)).ratio() for x, y in ((a, b), (a2, b2)))
    if bool(OTHER_WORK_RE.match(a2)) != bool(OTHER_WORK_RE.match(b2)):
        score = min(score, 0.5)   # an erratum, a reply or a comment is a different work from the paper it names
    return score


def resolve_s2(ident):
    kind, v = id_kind(ident)
    if kind == "title":
        d = s2_get("/paper/search/match", {"query": v, "fields": S2_FIELDS})
        p = ((d or {}).get("data") or [None])[0]
    elif kind == "openalex":
        return None
    else:
        pid = {"doi": f"DOI:{v}", "arxiv": f"ARXIV:{v}", "s2": v}[kind]
        p = s2_get(f"/paper/{urllib.parse.quote(pid, safe=':')}", {"fields": S2_FIELDS})
    return from_s2(p, "lookup") if p else None


def resolve_oa(ident):
    kind, v = id_kind(ident)
    if kind == "doi":
        return from_oa(oa_get(f"/works/doi:{v}", {"select": OA_SELECT}), "lookup")
    if kind == "openalex":
        return from_oa(oa_get(f"/works/{v}", {"select": OA_SELECT}), "lookup")
    if kind == "arxiv":
        r = oa_get(f"/works/doi:10.48550/arxiv.{v}", {"select": OA_SELECT})
        return from_oa(r, "lookup") if r else None
    if kind == "title":
        # Title filter first (ranks exact titles well), then free search: a plain search for
        # "LoRA: Low-Rank Adaptation of Large Language Models" ranks QA-LoRA above LoRA.
        cands = []
        q = re.sub(r"[,:|()]", " ", v)
        for params in ({"filter": f"title.search:{q}", "per-page": 10},
                       {"search": v, "per-page": 10}):
            d = oa_get("/works", {**params, "select": OA_SELECT})
            cands += [c for c in (from_oa(w, "lookup") for w in (d or {}).get("results", [])) if c]
            if cands and max(title_score(c["title"], v) for c in cands) >= 0.95:
                break
        return max(cands, key=lambda c: title_score(c["title"], v)) if cands else None
    return None


def _try(fn, ident, name):
    try:
        return fn(ident)
    except Exception as e:
        log(f"  {name} lookup failed: {e}")
        LAST_ERRORS.append(f"{name}: {e}")
        return None


def resolve_arxiv_api(arxiv_id):
    """arXiv's own API: always knows a real arXiv id, even when S2 is rate-limited and OpenAlex
    lacks the preprint record."""
    root = arxiv_xml({"id_list": norm_arxiv(arxiv_id)})
    entry = root.find("a:entry", ATOM)
    if entry is None or not entry.findtext("a:title", "", ATOM).strip():
        return None
    r = from_arxiv_entry(entry, "lookup")
    return r if r["title"].lower() != "error" else None


def resolve_arxiv_title(title):
    """Best arXiv match for a title (AND of its longer words; robust to symbol differences)."""
    words = re.findall(r"[A-Za-z]{4,}", title)[:8]
    if not words:
        return None
    root = arxiv_xml({"search_query": " AND ".join(f"ti:{w}" for w in words), "max_results": 10})
    cands = [from_arxiv_entry(e, "lookup") for e in root.findall("a:entry", ATOM)]
    cands = [c for c in cands if c["title"]]
    return max(cands, key=lambda c: title_score(c["title"], title)) if cands else None


def resolve(ident):
    """Resolve one paper in every source. Returns (record, verified, title_similarity).

    Candidates are only merged when their titles agree, so two different closest hits from
    the two sources never get fused into one fake record. When unverified, the record is the
    closest candidate, for the caller to show as such.
    """
    kind, v = id_kind(ident)
    LAST_ERRORS.clear()
    first = lambda r: norm_title((r["authors"].split(";")[0].split() or [""])[-1])  # noqa: E731
    s2 = _try(resolve_s2, ident, "s2")
    oa = _try(resolve_oa, ident, "openalex")
    ax = None
    if kind == "arxiv":
        # arXiv itself is the authority for an arXiv id. Aggregator records under that id can be
        # wrong (seen: OpenAlex's record for LoRA's arXiv DOI carries another paper's title).
        ax = _try(resolve_arxiv_api, v, "arxiv")
        if ax:
            if oa and title_score(oa["title"], ax["title"]) < 0.9:
                log(f"  openalex record for {v} has a different title ({oa['title']!r}); ignored")
                oa = None
            if s2 and title_score(s2["title"], ax["title"]) < 0.9:
                s2 = None
            if not oa:  # look for the paper's own OpenAlex record by title, same first author
                oa = _try(resolve_oa, ax["title"], "openalex")
                if oa and (first(oa) != first(ax) or title_score(oa["title"], ax["title"]) < 0.9):
                    oa = None
    # Cross-fill: if one source missed, ask it again with what the other one found.
    if s2 and not oa:
        oa = _try(resolve_oa, s2["doi"] or s2["title"], "openalex")
    if oa and not s2:
        s2 = _try(resolve_s2, oa["doi"] or (f"arxiv:{oa['arxiv']}" if oa["arxiv"] else oa["title"]), "s2")
    if kind == "title" and not any(c and title_score(c["title"], v) >= 0.9 for c in (s2, oa)):
        ax = _try(resolve_arxiv_title, v, "arxiv")  # preprints, and a fallback when S2 is unavailable
    cands = [c for c in (s2, oa, ax) if c]
    if not cands:
        return None, False, 0.0
    # The title to agree with: the query for title lookups; for identifiers, the authoritative
    # record (arXiv for arXiv ids, otherwise the record fetched directly by the identifier).
    target = v if kind == "title" else (ax or cands[0])["title"]
    scored = sorted(((title_score(c["title"], target), c) for c in cands), key=lambda x: -x[0])
    good = [c for s, c in scored if s >= 0.9]
    if good:
        return merge_group(good), True, round(scored[0][0], 3)
    return scored[0][1], False, round(scored[0][0], 3)


def lookup_lines(ids):
    """[(line dict, verified)] for each identifier, as `lookup` prints them."""
    out = []
    for ident in ids:
        rec, ok, score = resolve(ident)
        slim = {k: rec[k] for k in FIELDS if k != "abstract"} if rec else None
        out.append(({"query": ident, "verified": ok, "title_similarity": score,
                     "checked": time.strftime("%Y-%m-%d"),
                     "match" if ok else "closest_candidate": slim}, ok))
    return out


def cmd_lookup(a):
    """Verify papers exist. Exit code 0 = all verified, 1 = at least one not verified."""
    got = lookup_lines(a.ids)
    lines = [json.dumps(d, ensure_ascii=False) for d, _ in got]
    for line in lines:
        print(line)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0 if all(ok for _, ok in got) else 1


# ---------------------------------------------------------------- chase

def chase_refs(seed, a):
    p = resolve_s2(a["id"]) if not seed.get("s2_id") else seed
    if p and p.get("s2_id"):
        out, offset = [], 0
        while len(out) < a["limit"]:
            d = s2_get(f"/paper/{p['s2_id']}/references",
                       {"fields": S2_FIELDS, "limit": 1000, "offset": offset})
            if not d or not d.get("data"):
                break
            out += [r for r in (from_s2(x.get("citedPaper"), f"refs:{a['id']}") for x in d["data"]) if r]
            if "next" not in d:
                break
            offset = d["next"]
        if out:
            return out[:a["limit"]]
    # Fallback: OpenAlex referenced_works, fetched 50 at a time.
    w = oa_get(f"/works/{seed['openalex']}", {"select": "referenced_works"}) if seed.get("openalex") else None
    ids = [x.rsplit("/", 1)[-1] for x in (w or {}).get("referenced_works", [])][:a["limit"]]
    out = []
    for i in range(0, len(ids), 50):
        d = oa_get("/works", {"filter": "openalex:" + "|".join(ids[i:i + 50]),
                              "per-page": 50, "select": OA_SELECT})
        out += [r for r in (from_oa(x, f"refs:{a['id']}") for x in (d or {}).get("results", [])) if r]
    return out


def chase_cites(seed, a):
    """Citing papers. OpenAlex first, because it can sort them by their own citation count.

    OpenAlex sometimes splits one paper's citations across duplicate records (seen: 33 citing
    works on OpenAlex vs 415 on Semantic Scholar). When OpenAlex covers less than half of the
    best known citation count, Semantic Scholar's citing papers are added; merge dedups them.
    """
    out, oa_total = [], 0
    if seed.get("openalex"):
        params = {"filter": f"cites:{seed['openalex']}", "per-page": 200, "cursor": "*",
                  "select": OA_SELECT,
                  "sort": "publication_date:desc" if a["sort"] == "recent" else "cited_by_count:desc"}
        if a.get("from_year"):
            params["filter"] += f",from_publication_date:{a['from_year']}-01-01"
        while len(out) < a["limit"]:
            d = oa_get("/works", params)
            if not d:
                break
            oa_total = oa_total or d["meta"]["count"]
            out += [r for r in (from_oa(w, f"cites:{a['id']}") for w in d["results"]) if r]
            params["cursor"] = d["meta"].get("next_cursor")
            if not params["cursor"] or not d["results"]:
                break
        out = out[:a["limit"]]
    STATS["openalex_citing_total"] = oa_total
    known = seed["citations"] or 0
    if seed.get("s2_id") and (not out or (not a.get("from_year") and oa_total < 0.5 * known)):
        if out:
            STATS["note"] = (f"OpenAlex lists {oa_total} citing works but the paper has {known} "
                             "citations elsewhere; added Semantic Scholar citing papers")
            log(f"  {STATS['note']}")
        s2, offset = [], 0
        while len(s2) < max(a["limit"], 1000):
            d = s2_get(f"/paper/{seed['s2_id']}/citations",
                       {"fields": S2_FIELDS, "limit": 1000, "offset": offset})
            if not d or not d.get("data"):
                break
            s2 += [r for r in (from_s2(x.get("citingPaper"), f"cites:{a['id']}") for x in d["data"]) if r]
            if "next" not in d:
                break
            offset = d["next"]
        # S2 returns citing papers unsorted: apply the same year filter and order as OpenAlex.
        s2 = [r for r in s2 if not a.get("from_year") or (r["year"] and int(r["year"]) >= a["from_year"])]
        s2.sort(key=(lambda r: r["year"] or "") if a["sort"] == "recent" else (lambda r: r["citations"] or 0),
                reverse=True)
        out += s2[:a["limit"]]
    return out


CHASE_ARGS = ("id", "direction", "sort", "from_year", "limit")


def run_chase(out, id, direction="both", sort="citations", from_year=None, limit=300):  # noqa: A002
    """Chase one seed paper and write <out> and its run log. Returns the exit code; raises LitError when the
    seed cannot be resolved."""
    seed, ok, score = resolve(id)
    if not ok:
        hint = f" (closest: {seed['title']!r}, similarity {score})" if seed else ""
        raise LitError(f"could not resolve seed paper: {id}{hint}")
    log(f"seed: {seed['title']} ({seed['year']})  s2={seed['s2_id'] or '-'} openalex={seed['openalex'] or '-'}")
    a = {"id": id, "direction": direction, "sort": sort, "from_year": from_year, "limit": limit}
    results, entries = [], []
    for name, fn in (("refs", chase_refs), ("cites", chase_cites)):
        if direction not in (name, "both"):
            continue
        entry = {"source": name, "seed": seed["key"], "seed_title": seed["title"]}
        STATS.clear()
        try:
            got = fn(seed, a)
            entry.update(status="ok", retrieved=len(got), capped_at_limit=len(got) >= limit)
            results += got
        except Exception as e:
            entry.update(status="failed", error=str(e), retrieved=0)
        log(f"  {name}: {entry['retrieved']}" + (f"  FAILED: {entry.get('error')}" if entry["status"] != "ok" else ""))
        entries.append({**entry, **STATS})
    write_jsonl(out, results)
    log(f"wrote {len(results)} records to {out}")
    return write_run_log(out, "chase", {**a, "out": out}, entries, len(results))


def cmd_chase(a):
    try:
        return run_chase(a.out, **{k: getattr(a, k) for k in CHASE_ARGS})
    except LitError as e:
        sys.exit(f"researchrsi lit chase: {e}")


# ---------------------------------------------------------------- merge / dedup

def merge_group(rs):
    """Combine records of the same paper. Prefer the published version's metadata."""
    rs = sorted(rs, key=lambda r: (not r["doi"], r["sources"] == "arxiv"))
    m = dict(rs[0])
    for r in rs[1:]:
        for f in FIELDS:
            if not m[f] and r[f]:
                m[f] = r[f]
    if len(max((r["abstract"] for r in rs), key=len)) > len(m["abstract"]):
        m["abstract"] = max((r["abstract"] for r in rs), key=len)
    m["citations"] = max((r["citations"] for r in rs if r["citations"] != ""), default="")
    m["sources"] = ";".join(sorted({s for r in rs for s in r["sources"].split(";") if s}))
    m["found_by"] = ";".join(sorted({s for r in rs for s in r["found_by"].split(";") if s}))
    # Year of the published version: OpenAlex dates the DOI record, while S2 and arXiv often
    # carry the preprint year. A gap of more than a year means the DOI record is a later
    # re-deposit or bad metadata (seen in practice), so the earliest year wins then.
    earliest = min((r["year"] for r in rs if r["year"]), default="")
    published = [r["year"] for r in rs if r["year"] and r["doi"] and "openalex" in r["sources"]]
    m["year"] = published[0] if published and int(published[0]) - int(earliest) <= 1 else earliest
    # Identifiers of other versions (e.g. conference DOI vs journal DOI) are kept, not dropped.
    alt = {x for r in rs for x in r["alt_ids"].split(";") if x}
    for r in rs:
        for f, pre in (("doi", "doi:"), ("arxiv", "arxiv:"), ("openalex", "openalex:")):
            if r[f] and r[f] != m[f]:
                alt.add(pre + r[f])
    m["alt_ids"] = ";".join(sorted(alt))
    m["key"] = record(**{k: m[k] for k in FIELDS if k != "key"})["key"]
    return m


def first_author(r):
    a = r["authors"].split(";")[0].strip()
    return norm_title(a.split()[-1]) if a else ""


def same_work(r1, r2):
    """Title-only matches merge only if year (within 1) and first-author surname do not disagree."""
    if r1["year"] and r2["year"] and abs(int(r1["year"]) - int(r2["year"])) > 1:
        return False
    a1, a2 = first_author(r1), first_author(r2)
    return not (a1 and a2 and a1 != a2)


def dedup(records):
    """Union-find over shared identifiers (DOI, arXiv, S2, OpenAlex). Records that share only a
    normalized title are merged only when same_work() agrees; otherwise both are kept."""
    parent = list(range(len(records)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen, by_title = {}, {}
    for i, r in enumerate(records):
        t = norm_title(r["title"])
        keys = [f"doi:{r['doi']}" if r["doi"] else "", f"arxiv:{r['arxiv']}" if r["arxiv"] else "",
                f"s2:{r['s2_id']}" if r["s2_id"] else "", f"oa:{r['openalex']}" if r["openalex"] else ""]
        for k in filter(None, keys):
            if k in seen:
                parent[find(i)] = find(seen[k])
            else:
                seen[k] = i
        if len(t) >= 25:
            same = by_title.setdefault(t, [])
            for j in same:
                if same_work(r, records[j]):
                    parent[find(i)] = find(j)
                    break
            same.append(i)
    groups = {}
    for i in range(len(records)):
        groups.setdefault(find(i), []).append(records[i])
    return [merge_group(g) for g in groups.values()]


def read_any(path):
    if path.endswith(".csv"):
        with open(path, encoding="utf-8-sig", newline="") as f:
            return [record(**{k: v for k, v in r.items() if k in FIELDS}) for r in csv.DictReader(f)]
    with open(path, encoding="utf-8") as f:
        return [record(**{k: v for k, v in json.loads(line).items() if k in FIELDS})
                for line in f if line.strip()]


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def cmd_merge(a):
    rows = []
    for p in a.inputs:
        got = read_any(p)
        log(f"  {p}: {len(got)}")
        rows += got
    merged = dedup(rows)
    merged.sort(key=lambda r: (-(r["citations"] or 0), r["title"].lower()))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(merged)
    write_jsonl(os.path.splitext(a.out)[0] + ".jsonl", merged)
    log(f"{len(rows)} records in, {len(merged)} unique out -> {a.out}")
    return 0


def cmd_recall(a):
    """Seeds file: one paper per line (title, DOI or arXiv id). '#' lines are comments."""
    recs = read_any(a.records)
    by_id = {}
    for r in recs:
        for k in (r["doi"], r["arxiv"], r["s2_id"], r["openalex"]):
            if k:
                by_id[k.lower()] = r
    titles = [(norm_title(r["title"]), r) for r in recs]
    with open(a.seeds, encoding="utf-8") as f:
        seeds = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    def routes(r):
        tags = r["found_by"].split(";")
        kw = sorted({t.split(":", 1)[0] for t in tags if t.startswith(("openalex:", "s2:", "arxiv:"))})
        ch = sorted({t.split(":", 1)[0] for t in tags if t.startswith(("refs:", "cites:"))})
        return kw, ch

    hit = found_any = 0
    for s in seeds:
        kind, v = id_kind(s)
        r = by_id.get(v.lower()) if kind != "title" else None
        if not r and kind == "title":
            nt = norm_title(v)
            r = next((r for t, r in titles if t == nt), None) or next(
                (r for t, r in titles if difflib.SequenceMatcher(None, t, nt).ratio() >= 0.92), None)
        if not r:
            print(f"MISSED              {s}")
            continue
        found_any += 1
        kw, ch = routes(r)
        if kw or ch:
            hit += 1
            print(f"FOUND               {s}   [keyword: {','.join(kw) or '-'} | chase: {','.join(ch) or '-'}]")
        else:
            print(f"FOUND (lookup only) {s}   [not found by any search or chase; does not count]")
    print(f"seed recovery by search/chase: {hit}/{len(seeds)}"
          + (f"  ({found_any - hit} present only via lookup)" if found_any > hit else ""))
    return 0


# ---------------------------------------------------------------- CLI

def add_search_args(s, limit=200, limit_help=None):
    """The search options, shared with `researchrsi novelty search`."""
    s.add_argument("--block", action="append",
                   help='concept block, synonyms separated by "|"; repeat to AND blocks')
    s.add_argument("--exclude", help='terms that must not appear in title or abstract, separated by "|" '
                                    '(homonyms, e.g. "LoRaWAN | LPWAN | IoT")')
    s.add_argument("--field", choices=["title_abstract", "title"], default="title_abstract",
                   help="where blocks must match; title finds papers ABOUT a method rather than papers using it")
    s.add_argument("--query", help="raw query passed unchanged to the source (use with one --source)")
    s.add_argument("--source", default="all", help="openalex, s2, arxiv, a comma list, or all")
    s.add_argument("--from-year", type=int)
    s.add_argument("--to-year", type=int)
    s.add_argument("--sort", choices=["relevance", "citations", "recent"], default="relevance")
    s.add_argument("--limit", type=int, default=limit, help=limit_help or f"max records per source (default {limit})")


def add_parsers(sub):
    import argparse
    top = sub.add_parser("lit", help="literature search: search, chase, lookup, merge, recall",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ls = top.add_subparsers(dest="lit_cmd", metavar="<subcommand>")
    ls.required = True

    s = ls.add_parser("search", help="search one or more sources")
    add_search_args(s)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_search)

    c = ls.add_parser("chase", help="citation chasing from one paper")
    c.add_argument("--id", required=True, help="DOI, arXiv id, OpenAlex W-id, S2 id, or exact title")
    c.add_argument("--direction", choices=["refs", "cites", "both"], default="both")
    c.add_argument("--sort", choices=["citations", "recent"], default="citations", help="order of citing papers")
    c.add_argument("--from-year", type=int, help="only citing papers from this year on")
    c.add_argument("--limit", type=int, default=300, help="max per direction")
    c.add_argument("--out", required=True)
    c.set_defaults(fn=cmd_chase)

    lk = ls.add_parser("lookup", help="verify papers exist; exit 1 if any is unverified")
    lk.add_argument("ids", nargs="+", help="DOI, arXiv id, OpenAlex id, S2 id, or title")
    lk.add_argument("--out", help="append results as JSON lines to this file (kept apart from search runs)")
    lk.set_defaults(fn=cmd_lookup)

    m = ls.add_parser("merge", help="merge and dedup JSONL/CSV files into records.csv")
    m.add_argument("inputs", nargs="+")
    m.add_argument("--out", required=True)
    m.set_defaults(fn=cmd_merge)

    r = ls.add_parser("recall", help="check which seed papers a records file contains")
    r.add_argument("--records", required=True)
    r.add_argument("--seeds", required=True)
    r.set_defaults(fn=cmd_recall)
