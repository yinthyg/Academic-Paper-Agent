from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import models
from .config import settings


def _paper_dir(paper_id: int) -> Path:
    return settings.STUDENT_PAPERS_DIR / str(paper_id)


def create_student_paper(
    db: Session,
    user: models.User,
    title: str,
) -> models.StudentPaper:
    """创建学生论文记录与对应的工作区目录与初始 paper_content.json（Tiptap JSON）。"""
    paper = models.StudentPaper(
        user_id=user.id,
        title=title.strip() or "Untitled",
        content_path="",  # 稍后填充
    )
    db.add(paper)
    db.commit()
    db.refresh(paper)

    # 文件系统结构
    paper_dir = _paper_dir(paper.id)
    paper_dir.mkdir(parents=True, exist_ok=True)
    content_path = paper_dir / "paper_content.json"

    # 写入初始内容（Tiptap JSON）
    import json as _json

    doc: dict[str, Any] = {
        "type": "doc",
        "content": [
            {"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": paper.title}]},
            {"type": "paragraph", "content": [{"type": "text", "text": f"创建时间：{datetime.utcnow().isoformat()}Z"}]},
            {"type": "paragraph"},
        ],
    }
    content_path.write_text(_json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    paper.content_path = str(content_path)
    db.commit()
    db.refresh(paper)

    return paper


def load_student_paper_content(paper: models.StudentPaper) -> str:
    path = Path(paper.content_path)
    if not path.exists():
        return ""
    # Best-effort: if JSON (tiptap), return plain text for backward endpoints/mentor context.
    if path.suffix.lower() == ".json":
        try:
            import json as _json
            from .workspace_export import tiptap_json_to_text

            return tiptap_json_to_text(_json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return ""
    return path.read_text(encoding="utf-8")


def save_student_paper_content(paper: models.StudentPaper, content: str) -> None:
    path = Path(paper.content_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Deprecated: student_papers/save writes legacy plain text only.
    # Tiptap JSON is the single source of truth, saved via /api/workspace/save.
    legacy_path = path.with_name("paper_legacy.md")
    legacy_path.write_text(content or "", encoding="utf-8")

