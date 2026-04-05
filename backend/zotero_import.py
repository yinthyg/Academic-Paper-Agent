from typing import Any, Dict, List

import requests

from .config import settings


def import_to_zotero(papers: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Push selected papers into Zotero via Web API.
    NOTE:
      - Requires ZOTERO_USER_ID and ZOTERO_API_KEY to be set in config/env.
      - This does not download PDFs; Zotero connector can later attach PDFs.
    """
    user_id = getattr(settings, "ZOTERO_USER_ID", None)
    api_key = getattr(settings, "ZOTERO_API_KEY", None)
    if not user_id or not api_key:
        raise ValueError("ZOTERO_USER_ID / ZOTERO_API_KEY 未配置，无法导入到 Zotero")

    url = f"https://api.zotero.org/users/{user_id}/items"
    headers = {
        "Zotero-API-Key": api_key,
        "Content-Type": "application/json",
    }

    items: List[Dict[str, Any]] = []
    for p in papers:
        title = p.get("title") or ""
        authors = p.get("authors") or []
        abstract = p.get("abstract") or ""
        year = p.get("year")
        doi = p.get("doi") or ""
        journal = p.get("journal") or ""

        creators = []
        for a in authors:
            name = str(a or "").strip()
            if not name:
                continue
            creators.append({"creatorType": "author", "name": name})

        items.append(
            {
                "itemType": "journalArticle",
                "title": title,
                "creators": creators,
                "abstractNote": abstract,
                "date": str(year) if year else "",
                "DOI": doi,
                "publicationTitle": journal,
            }
        )

    resp = requests.post(url, json=items, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json() or {}

