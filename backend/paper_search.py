import os
import time
import requests
from threading import Lock

SEMANTIC_API_KEY = os.getenv("SEMANTIC_SCHOLAR_API_KEY")

BASE_URL = "https://api.semanticscholar.org/graph/v1/paper/search"


# Basic global rate limiter for Semantic Scholar calls (process-wide).
_rate_lock = Lock()
_last_call_ts = 0.0


def _rate_limit(min_interval_s: float = 1.2) -> None:
    global _last_call_ts
    with _rate_lock:
        now = time.time()
        wait = max(0.0, min_interval_s - (now - _last_call_ts))
        if wait > 0:
            time.sleep(wait)
        _last_call_ts = time.time()


def search_papers(query: str, limit: int = 20, offset: int = 0):
    """
    Semantic Scholar 搜索（带限流 + 重试）
    """

    headers = {}
    if SEMANTIC_API_KEY:
        headers["x-api-key"] = SEMANTIC_API_KEY

    # NOTE: Semantic Scholar Graph API 'fields' is strict. Requesting an invalid field
    # returns 400. 'openAccessPdf' often needs a nested selector like 'openAccessPdf.url'.
    fields_primary = "title,authors,year,venue,abstract,doi,citationCount,openAccessPdf.url"
    fields_fallback = "title,authors,year,venue,abstract,doi,citationCount"

    params = {
        "query": query,
        "limit": limit,
        "offset": offset,
        "fields": fields_primary,
    }

    max_retries = 3

    for attempt in range(max_retries):
        try:
            _rate_limit()

            resp = requests.get(BASE_URL, params=params, headers=headers, timeout=10)

            if resp.status_code == 429:
                # ✅ 被限流 → 指数退避
                wait_time = 2 ** attempt
                print(f"[SemanticScholar] Rate limited. Retry in {wait_time}s")
                time.sleep(wait_time)
                continue

            # If fields contains an invalid selector, Semantic Scholar returns 400.
            # Fallback once to a reduced fields list.
            if resp.status_code == 400 and params.get("fields") != fields_fallback:
                params["fields"] = fields_fallback
                continue

            resp.raise_for_status()
            data = resp.json()

            papers = []

            for p in data.get("data", []):
                papers.append({
                    "title": p.get("title"),
                    "authors": [a.get("name") for a in p.get("authors", []) if a.get("name")],
                    "year": p.get("year"),
                    "journal": p.get("venue"),
                    "abstract": p.get("abstract"),
                    "doi": p.get("doi"),
                    "citation_count": p.get("citationCount") or 0,
                    "pdf_url": ((p.get("openAccessPdf") or {}) if isinstance(p.get("openAccessPdf"), dict) else {}).get("url"),
                })

            # Basic rerank: citation count then year (helps stability a bit).
            papers.sort(
                key=lambda x: ((x.get("citation_count") or 0), (x.get("year") or 0)),
                reverse=True,
            )
            return papers

        except Exception as e:
            print(f"[SemanticScholar ERROR] attempt {attempt+1}: {e}")

            if attempt == max_retries - 1:
                # Final fallback: return empty to avoid polluting RAG contexts.
                return []

    # If we exhausted retries (e.g., persistent 429) return empty.
    return []