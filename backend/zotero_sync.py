import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from . import models
from .config import settings
from .document_processing import detect_mime_type


@dataclass
class ZoteroParsedItem:
    doi: str = ""
    title: str = ""
    authors: str = ""
    abstract: str = ""
    year: Optional[int] = None
    pdf_path: str = ""


def _find_zotero_sqlite(zotero_dir: Path) -> Optional[Path]:
    """
    Typical Zotero layout:
      <ZOTERO_DATA_DIR>/zotero.sqlite
      <ZOTERO_DATA_DIR>/storage/<key>/<file>.pdf
    """
    candidate = zotero_dir / "zotero.sqlite"
    if candidate.exists():
        return candidate
    # Some users keep profile in "Zotero" folder inside.
    for alt in [zotero_dir / "Zotero" / "zotero.sqlite", zotero_dir / "data" / "zotero.sqlite"]:
        if alt.exists():
            return alt
    return None


def _safe_int_year(s: str) -> Optional[int]:
    s = (s or "").strip()
    if not s:
        return None
    # accept "2023-.." "2023" etc.
    for i in range(len(s)):
        if s[i : i + 4].isdigit():
            try:
                y = int(s[i : i + 4])
                if 1800 <= y <= 2100:
                    return y
            except Exception:
                pass
    return None


def _parse_creators(creators: List[Tuple[str, str]]) -> str:
    # creators list: (firstName, lastName)
    names: List[str] = []
    for first, last in creators:
        first = (first or "").strip()
        last = (last or "").strip()
        if first and last:
            names.append(f"{last} {first}")
        else:
            names.append(last or first)
    # cap length
    joined = ", ".join([n for n in names if n])
    return joined[:500]


def _resolve_attachment_path(base_dir: Path, attachment_path: str) -> str:
    """
    Zotero stores attachment paths sometimes like:
      storage:ABCD1234/paper.pdf
    or an absolute path.
    """
    p = (attachment_path or "").strip()
    if not p:
        return ""
    if p.startswith("storage:"):
        rel = p[len("storage:") :]
        return str((base_dir / "storage" / rel).resolve())
    # keep as-is (absolute or relative)
    try:
        return str(Path(p).resolve())
    except Exception:
        return p


def parse_zotero_items(zotero_data_dir: Optional[str] = None, limit: int = 2000) -> List[ZoteroParsedItem]:
    """
    Best-effort parse Zotero SQLite DB for basic metadata.
    This is intentionally conservative and avoids requiring Zotero UI.
    """
    base_dir = Path(zotero_data_dir or settings.ZOTERO_DATA_DIR)
    db_path = _find_zotero_sqlite(base_dir)
    if not db_path:
        return []

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Map fieldName -> fieldID
    field_id: Dict[str, int] = {}
    for row in cur.execute("SELECT fieldID, fieldName FROM fields"):
        field_id[row["fieldName"]] = int(row["fieldID"])

    def get_field(item_id: int, name: str) -> str:
        fid = field_id.get(name)
        if not fid:
            return ""
        r = cur.execute(
            """
            SELECT v.value AS value
            FROM itemData d
            JOIN itemDataValues v ON d.valueID = v.valueID
            WHERE d.itemID = ? AND d.fieldID = ?
            """,
            (item_id, fid),
        ).fetchone()
        return (r["value"] if r else "") or ""

    # Choose only "regular items" (exclude attachments/notes)
    items = cur.execute(
        """
        SELECT itemID
        FROM items
        WHERE itemID NOT IN (SELECT itemID FROM itemAttachments)
          AND itemID NOT IN (SELECT itemID FROM itemNotes)
        ORDER BY itemID DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()

    out: List[ZoteroParsedItem] = []
    for row in items:
        item_id = int(row["itemID"])
        title = get_field(item_id, "title")
        if not title:
            continue
        doi = get_field(item_id, "DOI")
        abstract = get_field(item_id, "abstractNote")
        date = get_field(item_id, "date")
        year = _safe_int_year(date)

        # creators
        creator_rows = cur.execute(
            """
            SELECT c.firstName AS firstName, c.lastName AS lastName
            FROM itemCreators ic
            JOIN creators c ON ic.creatorID = c.creatorID
            WHERE ic.itemID = ?
            ORDER BY ic.orderIndex ASC
            """,
            (item_id,),
        ).fetchall()
        creators = [(r["firstName"], r["lastName"]) for r in creator_rows]
        authors = _parse_creators(creators)

        # attachment path (first pdf)
        att = cur.execute(
            """
            SELECT ia.path AS path, ia.contentType AS contentType
            FROM itemAttachments ia
            WHERE ia.parentItemID = ?
            ORDER BY ia.itemID ASC
            """,
            (item_id,),
        ).fetchall()
        pdf_path = ""
        for a in att:
            ctype = (a["contentType"] or "").lower()
            p = a["path"] or ""
            if ctype == "application/pdf" or p.lower().endswith(".pdf"):
                pdf_path = _resolve_attachment_path(base_dir, p)
                break

        out.append(
            ZoteroParsedItem(
                doi=(doi or "").strip(),
                title=(title or "").strip(),
                authors=authors,
                abstract=(abstract or "").strip(),
                year=year,
                pdf_path=pdf_path,
            )
        )

    conn.close()
    return out


def sync_zotero(
    db: Session,
    zotero_data_dir: Optional[str] = None,
    *,
    uploader_id: Optional[int] = None,
    index_pdfs: bool = True,
    force_reindex: bool = False,
) -> Dict[str, int]:
    """
    Sync Zotero items into local SQLite table zotero_items.
    Dedup strategy:
      - prefer DOI
      - fallback to title (case-insensitive)
    """
    items = parse_zotero_items(zotero_data_dir=zotero_data_dir)
    added = 0
    updated = 0
    skipped = 0
    indexed = 0
    indexed_skipped = 0

    for it in items:
        doi_key = it.doi.strip().lower() if it.doi else ""
        title_key = it.title.strip().lower()

        existing = None
        if doi_key:
            existing = (
                db.query(models.ZoteroItem)
                .filter(models.ZoteroItem.doi == doi_key)
                .first()
            )
        if existing is None:
            existing = (
                db.query(models.ZoteroItem)
                .filter(models.ZoteroItem.title.ilike(it.title))
                .first()
            )

        if existing:
            # Update if any field changed
            changed = False
            for attr, val in [
                ("doi", doi_key or existing.doi),
                ("authors", it.authors),
                ("abstract", it.abstract),
                ("year", it.year),
                ("pdf_path", it.pdf_path),
            ]:
                if val is not None and getattr(existing, attr) != val:
                    setattr(existing, attr, val)
                    changed = True
            if changed:
                updated += 1
            else:
                skipped += 1
            # Continue to ingestion/index step using (possibly updated) existing record
            zot_item = existing
        else:
            zot_item = models.ZoteroItem(
                doi=doi_key or None,
                title=it.title,
                authors=it.authors or None,
                abstract=it.abstract or None,
                year=it.year,
                pdf_path=it.pdf_path or None,
                source="zotero",
            )
            db.add(zot_item)
            added += 1
            # flush to get id for later usage
            db.flush()

        # Optional: ingest PDF into local Document + build RAG index
        if index_pdfs and zot_item.pdf_path and uploader_id is not None:
            try:
                pdf_path = Path(zot_item.pdf_path)
                if pdf_path.exists():
                    # Find existing document by path
                    doc = (
                        db.query(models.Document)
                        .filter(models.Document.path == str(pdf_path))
                        .first()
                    )
                    if doc is None:
                        doc = models.Document(
                            filename=pdf_path.name,
                            original_name=pdf_path.name,
                            size_bytes=int(pdf_path.stat().st_size),
                            uploader_id=uploader_id,
                            group_id=None,
                            is_private=False,  # Zotero library treated as shared by default
                            mime_type=detect_mime_type(pdf_path),
                            path=str(pdf_path),
                        )
                        db.add(doc)
                        db.flush()

                    # Reindex policy
                    if force_reindex:
                        from .rag import delete_document_from_index

                        try:
                            delete_document_from_index(doc.id)
                        except Exception:
                            pass

                    # Always ensure index exists; index_document is idempotent at Chroma-level only if IDs are unique.
                    # To avoid duplicates, force_reindex should be used when repeating sync on same documents.
                    from .rag import index_document

                    if force_reindex:
                        index_document(db, doc)
                        indexed += 1
                    else:
                        # Best-effort: skip indexing if paper_profile already exists
                        paper = (
                            db.query(models.Paper)
                            .filter(models.Paper.document_id == doc.id)
                            .first()
                        )
                        if paper and paper.profile_path and Path(paper.profile_path).exists():
                            indexed_skipped += 1
                        else:
                            index_document(db, doc)
                            indexed += 1
            except Exception:
                # don't break metadata sync
                pass

    db.commit()
    return {
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "total": len(items),
        "indexed": indexed,
        "indexed_skipped": indexed_skipped,
    }

