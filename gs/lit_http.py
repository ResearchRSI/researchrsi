"""HTTP for the literature tools (lit, fetch, cite, novelty): one User-Agent, per-host pacing, retries with backoff.

Standard library only. The User-Agent is neutral ("gated-scientist/0.1") and nothing in a request identifies the
caller unless the user sets one of two optional environment variables:
  S2_API_KEY       Semantic Scholar key, sent as the x-api-key header (higher rate limit, relevance search)
  OPENALEX_MAILTO  an address the user chooses to send as OpenAlex's `mailto` parameter (the faster polite pool)

Tests swap `opener` for a fake that serves recorded fixtures and set PACING to False, so nothing sleeps.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "gated-scientist/0.1"
S2 = "https://api.semanticscholar.org/graph/v1"
OA = "https://api.openalex.org"
ARXIV = "https://export.arxiv.org/api/query"

PACING = True          # per-host gaps and retry backoff; tests turn it off
_last_call = {}

# Hosts for which a caller prefers failing fast over waiting out rate limits (cite sets this for Semantic Scholar:
# other sources cover identity, and the gap is reported). After FAST_FAIL_STREAK consecutive 429s the host is
# skipped for FAST_FAIL_COOLDOWN seconds instead of retried.
FAST_FAIL_HOSTS = set()
FAST_FAIL_STREAK, FAST_FAIL_COOLDOWN = 3, 120
_rate = {}  # host -> {"streak": int, "until": timestamp}


class RateLimited(Exception):
    pass


def opener(url, headers, timeout):
    """One GET: (body bytes, content type). Raises urllib's HTTPError and URLError like urlopen does."""
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def _sleep(s):
    if PACING and s > 0:
        time.sleep(s)


def reset():
    """Forget pacing and rate-limit state (tests call this between cases)."""
    _last_call.clear()
    _rate.clear()


def http_get(url, host_gap=0.0, headers=None, raw=False, tries=6, missing=(404,), timeout=60, with_type=False):
    """GET with per-host pacing and exponential backoff on 429, 5xx and network errors.

    Returns parsed JSON, or the raw bytes when raw=True ((bytes, content type) when with_type=True too). A status in
    `missing` returns None: the resource does not exist, which is an answer, not a failure.
    """
    host = urllib.parse.urlparse(url).netloc
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    state = _rate.setdefault(host, {"streak": 0, "until": 0.0})
    if host in FAST_FAIL_HOSTS and time.time() < state["until"]:
        raise RateLimited(f"{host} rate-limited; skipped for {state['until'] - time.time():.0f}s more")
    delay = 2.0
    for attempt in range(tries):
        _sleep(host_gap - (time.time() - _last_call.get(host, 0)))
        _last_call[host] = time.time()
        try:
            body, ctype = opener(url, hdrs, timeout)
            state["streak"] = 0
            if raw:
                return (body, ctype) if with_type else body
            return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in missing:
                state["streak"] = 0
                return None
            if e.code == 429:
                state["streak"] += 1
                if host in FAST_FAIL_HOSTS and state["streak"] >= FAST_FAIL_STREAK:
                    state["until"] = time.time() + FAST_FAIL_COOLDOWN
                    raise RateLimited(f"{host} rate-limited ({state['streak']} x 429); "
                                      f"skipping it for {FAST_FAIL_COOLDOWN}s")
            if e.code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                raise
            log(f"  HTTP {e.code} from {host}, retrying in {delay:.0f}s")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == tries - 1:
                raise
            log(f"  network error from {host} ({e}), retrying in {delay:.0f}s")
        _sleep(delay)
        delay = min(delay * 2, 60)


def s2_get(path, params):
    key = os.environ.get("S2_API_KEY")
    url = f"{S2}{path}?{urllib.parse.urlencode(params)}"
    return http_get(url, host_gap=1.1, headers={"x-api-key": key} if key else None)


def oa_get(path, params):
    mailto = os.environ.get("OPENALEX_MAILTO")
    if mailto:
        params = {**params, "mailto": mailto}
    return http_get(f"{OA}{path}?{urllib.parse.urlencode(params)}", host_gap=0.12)


def arxiv_get(params):
    """Raw Atom XML from the arXiv API (bytes)."""
    return http_get(f"{ARXIV}?{urllib.parse.urlencode(params)}", host_gap=3.1, raw=True)


def log(msg):
    print(msg, file=sys.stderr, flush=True)
