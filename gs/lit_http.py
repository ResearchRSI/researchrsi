"""HTTP for the literature tools (lit, fetch, cite, novelty): one User-Agent, per-host pacing, retries with backoff.

Standard library only. The User-Agent is neutral ("researchrsi/0.1") and nothing in a request identifies the
caller unless the user sets one of these optional environment variables:
  S2_API_KEY       Semantic Scholar key, sent as the x-api-key header (higher rate limit, relevance search)
  RESEARCHRSI_MAILTO   an address the user chooses to send as OpenAlex's `mailto` parameter (the faster polite pool);
                   OPENALEX_MAILTO is read too. None is sent by default.

Rate limits (HTTP 429): the request is retried after the server's Retry-After (or an exponential backoff), and the
host is paced more slowly for the rest of the run. A caller that must not wait forever (cite verify) sets a
waiting budget with set_rate_budget(); once a host has used its share, a 429 raises RateLimited at once.

Tests swap `opener` for a fake that serves recorded fixtures and set PACING to False, so nothing sleeps (waits are
still counted against the budget).
"""
import email.utils
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "researchrsi/0.1"
S2 = "https://api.semanticscholar.org/graph/v1"
OA = "https://api.openalex.org"
ARXIV = "https://export.arxiv.org/api/query"
DBLP = "https://dblp.org/search/publ/api"

PACING = True          # per-host gaps and retry backoff; tests turn it off
_last_call = {}
_gap = {}              # host -> slower gap learned from 429s in this run

MAX_WAIT = 60.0        # one wait never exceeds this, whatever Retry-After says
MAX_GAP = 8.0          # the learned per-host gap stays below this
RATE_TRIES = 12        # 429 retries of one request when a waiting budget is set
RATE_BUDGET = None     # {"total": seconds, "per_host": seconds} once set_rate_budget() is called
_waited = {}           # host -> seconds spent waiting on 429s (the "" key holds the run total)


class RateLimited(Exception):
    pass


def set_rate_budget(total=300.0, per_host=180.0):
    """Wait out 429s for at most `per_host` seconds per host and `total` seconds overall in this run."""
    global RATE_BUDGET
    RATE_BUDGET = {"total": float(total), "per_host": float(per_host)}
    _waited.clear()


def _budget_left(host):
    if RATE_BUDGET is None:
        return float("inf")
    return min(RATE_BUDGET["total"] - _waited.get("", 0.0), RATE_BUDGET["per_host"] - _waited.get(host, 0.0))


def retry_after(err):
    """Seconds from a Retry-After header (delta-seconds or HTTP date), or None."""
    hdrs = getattr(err, "headers", None) or getattr(err, "hdrs", None) or {}
    try:
        v = hdrs.get("Retry-After") or hdrs.get("retry-after")
    except AttributeError:
        return None
    if not v:
        return None
    v = str(v).strip()
    if v.isdigit():
        return float(v)
    try:
        return max(0.0, email.utils.parsedate_to_datetime(v).timestamp() - time.time())
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def opener(url, headers, timeout):
    """One GET: (body bytes, content type). Raises urllib's HTTPError and URLError like urlopen does."""
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def _sleep(s):
    if PACING and s > 0:
        time.sleep(s)


def reset():
    """Forget pacing and rate-limit state, and the waiting budget (tests call this between cases)."""
    global RATE_BUDGET
    _last_call.clear()
    _gap.clear()
    _waited.clear()
    RATE_BUDGET = None


def http_get(url, host_gap=0.0, headers=None, raw=False, tries=6, missing=(404,), timeout=60, with_type=False):
    """GET with per-host pacing and exponential backoff on 429, 5xx and network errors.

    Returns parsed JSON, or the raw bytes when raw=True ((bytes, content type) when with_type=True too). A status in
    `missing` returns None: the resource does not exist, which is an answer, not a failure. A 429 is retried after
    Retry-After (capped at MAX_WAIT) and slows the host down for the rest of the run; with a waiting budget set, it is
    retried up to RATE_TRIES times while the budget lasts, then RateLimited is raised.
    """
    host = urllib.parse.urlparse(url).netloc
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    delay, errors, limited = 2.0, 0, 0
    while True:
        _sleep(max(host_gap, _gap.get(host, 0.0)) - (time.time() - _last_call.get(host, 0)))
        _last_call[host] = time.time()
        try:
            body, ctype = opener(url, hdrs, timeout)
            if raw:
                return (body, ctype) if with_type else body
            return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in missing:
                return None
            if e.code == 429:
                limited += 1
                _gap[host] = min(max(2 * _gap.get(host, host_gap), 1.0), MAX_GAP)
                wait = min(retry_after(e) or delay, MAX_WAIT)
                left = _budget_left(host)
                max_tries = RATE_TRIES if RATE_BUDGET is not None else tries
                if left <= 0 or limited >= max_tries:
                    if RATE_BUDGET is None:
                        raise
                    raise RateLimited(f"{host} rate-limited (HTTP 429) after {limited} tries and "
                                      f"{_waited.get(host, 0.0):.0f}s of waiting") from e
                wait = min(wait, left)
                _waited[host] = _waited.get(host, 0.0) + wait
                _waited[""] = _waited.get("", 0.0) + wait
                log(f"  HTTP 429 from {host}, retrying in {wait:.0f}s")
                _sleep(wait)
                delay = min(delay * 2, MAX_WAIT)
                continue
            errors += 1
            if e.code not in (500, 502, 503, 504) or errors >= tries:
                raise
            log(f"  HTTP {e.code} from {host}, retrying in {delay:.0f}s")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            errors += 1
            if errors >= tries:
                raise
            log(f"  network error from {host} ({e}), retrying in {delay:.0f}s")
        _sleep(delay)
        delay = min(delay * 2, 60)


def s2_get(path, params):
    key = os.environ.get("S2_API_KEY")
    url = f"{S2}{path}?{urllib.parse.urlencode(params)}"
    # The keyless pool is shared by everyone: go slower without a key.
    return http_get(url, host_gap=1.1 if key else 1.5, headers={"x-api-key": key} if key else None)


def oa_get(path, params):
    mailto = (os.environ.get("RESEARCHRSI_MAILTO") or os.environ.get("LABCREW_MAILTO")    # the older name still works
              or os.environ.get("OPENALEX_MAILTO"))
    if mailto:
        params = {**params, "mailto": mailto}
    return http_get(f"{OA}{path}?{urllib.parse.urlencode(params)}", host_gap=0.12 if mailto else 0.2)


def dblp_get(params):
    """DBLP publication search (JSON). DBLP sometimes answers automated clients with a browser check page instead;
    that is reported as an error, not parsed."""
    got = http_get(f"{DBLP}?{urllib.parse.urlencode({**params, 'format': 'json'})}", host_gap=1.0, raw=True,
                   with_type=True)
    if got is None:
        return None
    body, ctype = got
    if "json" not in (ctype or "").lower():
        raise RuntimeError(f"DBLP answered with {ctype or 'no content type'}, not JSON (a browser check page?)")
    return json.loads(body)


def arxiv_get(params):
    """Raw Atom XML from the arXiv API (bytes)."""
    return http_get(f"{ARXIV}?{urllib.parse.urlencode(params)}", host_gap=3.1, raw=True)


def log(msg):
    print(msg, file=sys.stderr, flush=True)
