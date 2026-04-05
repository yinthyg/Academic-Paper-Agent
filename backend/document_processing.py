import mimetypes
from pathlib import Path
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field

import pandas as pd
import pdfplumber
from docx import Document as DocxDocument
from pypdf import PdfReader


@dataclass
class DocumentElement:
    """文档元素基类，包含内容和元数据"""
    content: str
    type: str = "text"  # "text", "table", "heading"
    page_num: Optional[int] = None
    section_title: Optional[str] = None
    element_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于JSON序列化"""
        return {
            "content": self.content,
            "type": self.type,
            "page_num": self.page_num,
            "section_title": self.section_title,
            "element_id": self.element_id,
            "metadata": self.metadata,
        }


@dataclass 
class TableElement(DocumentElement):
    """表格元素"""
    table_data: List[List[str]] = field(default_factory=list)
    headers: List[str] = field(default_factory=list)
    caption: Optional[str] = None
    
    def __post_init__(self):
        self.type = "table"
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典，用于JSON序列化"""
        base = super().to_dict()
        base.update({
            "table_data": self.table_data,
            "headers": self.headers,
            "caption": self.caption,
        })
        return base
    
    def to_markdown(self) -> str:
        """将表格转换为Markdown格式"""
        if not self.table_data:
            return self.content
        
        lines = []
        if self.caption:
            lines.append(f"**{self.caption}**")
        
        if self.headers:
            lines.append("| " + " | ".join(str(h) for h in self.headers) + " |")
            lines.append("| " + " | ".join(["---"] * len(self.headers)) + " |")
        
        for row in self.table_data:
            lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
        
        return "\n".join(lines)


def detect_mime_type(file_path: Path) -> str:
    mime, _ = mimetypes.guess_type(str(file_path))
    return mime or "application/octet-stream"


def extract_tables_from_pdf(path: Path) -> List[TableElement]:
    """从PDF中提取表格及其元数据"""
    tables = []
    
    try:
        with pdfplumber.open(str(path)) as pdf:
            for page_num, page in enumerate(pdf.pages, start=1):
                page_text = page.extract_text() or ""
                page_tables = page.extract_tables()
                
                for table_idx, table in enumerate(page_tables):
                    if not table:
                        continue
                    
                    headers = table[0] if table else []
                    data = table[1:] if len(table) > 1 else []
                    caption = _extract_table_caption(page_text, table_idx)
                    
                    md_lines = []
                    if caption:
                        md_lines.append(f"**{caption}**")
                    if headers:
                        md_lines.append("| " + " | ".join(str(h) for h in headers) + " |")
                        md_lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
                    for row in data:
                        md_lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
                    
                    table_element = TableElement(
                        content="\n".join(md_lines),
                        page_num=page_num,
                        element_id=f"table_{page_num}_{table_idx}",
                        table_data=data,
                        headers=headers,
                        caption=caption,
                        metadata={
                            "source": "pdf",
                            "page": page_num,
                            "table_index": table_idx,
                            "row_count": len(data),
                            "col_count": len(headers),
                        }
                    )
                    tables.append(table_element)
    except Exception as e:
        print(f"Error extracting tables from PDF: {e}")
    
    return tables


def _extract_table_caption(page_text: str, table_index: int) -> Optional[str]:
    """从页面文本中提取表格标题"""
    import re
    
    patterns = [
        rf"Table\s+{table_index+1}[.:]?\s*([^\n]+)",
        rf"表\s*{table_index+1}[.:]?\s*([^\n]+)",
    ]
    
    for pattern in patterns:
        match = re.search(pattern, page_text, re.IGNORECASE)
        if match:
            return match.group(0).strip()
    
    return None


def extract_structured_content(path: Path) -> List[DocumentElement]:
    """提取文档的结构化内容（文本+表格+元数据）"""
    elements = []
    suffix = path.suffix.lower()
    
    if suffix == ".pdf":
        tables = extract_tables_from_pdf(path)
        table_pages = {t.page_num for t in tables}
        
        try:
            with pdfplumber.open(str(path)) as pdf:
                current_section = None
                
                for page_num, page in enumerate(pdf.pages, start=1):
                    text = page.extract_text() or ""
                    if not text.strip():
                        continue
                    
                    # 检测章节标题
                    lines = text.split('\n')
                    for line in lines[:5]:
                        if _is_section_header(line):
                            current_section = line.strip()
                            break
                    
                    # 添加表格元素
                    for table_elem in [t for t in tables if t.page_num == page_num]:
                        elements.append(table_elem)
                    
                    # 添加文本元素
                    elements.append(DocumentElement(
                        content=text,
                        page_num=page_num,
                        section_title=current_section,
                        metadata={"has_tables": page_num in table_pages}
                    ))
        except Exception as e:
            print(f"Error extracting structured content from PDF: {e}")
    
    elif suffix == ".docx":
        elements = _extract_structured_from_docx(path)
    
    elif suffix in {".txt", ".md"}:
        content = path.read_text(encoding="utf-8", errors="ignore")
        elements = _parse_text_structure(content)
    
    return elements


def _is_section_header(line: str) -> bool:
    """判断是否为章节标题"""
    import re
    
    patterns = [
        r"^\d+\.\s+",
        r"^[IVX]+\.\s+",
        r"^(Abstract|Introduction|Method|Methods|Results|Discussion|Conclusion|References)",
        r"^\d+\.\d+\s+",
    ]
    
    for pattern in patterns:
        if re.match(pattern, line, re.IGNORECASE):
            return True
    
    if len(line) < 100 and (line.isupper() or line.istitle()):
        return True
    
    return False


def _extract_structured_from_docx(path: Path) -> List[DocumentElement]:
    """从DOCX提取结构化内容"""
    elements = []
    
    try:
        doc = DocxDocument(str(path))
        current_section = None
        
        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            
            if para.style and para.style.name.startswith('Heading'):
                current_section = text
                elements.append(DocumentElement(
                    content=text,
                    type="heading",
                    section_title=current_section,
                    metadata={"style": para.style.name}
                ))
            else:
                elements.append(DocumentElement(
                    content=text,
                    section_title=current_section,
                ))
        
        # 提取表格
        for table_idx, table in enumerate(doc.tables):
            table_data = []
            headers = []
            
            for row_idx, row in enumerate(table.rows):
                row_data = [cell.text.strip() for cell in row.cells]
                if row_idx == 0:
                    headers = row_data
                else:
                    table_data.append(row_data)
            
            table_elem = TableElement(
                content="",
                element_id=f"table_{table_idx}",
                table_data=table_data,
                headers=headers,
                metadata={"source": "docx", "table_index": table_idx}
            )
            table_elem.content = table_elem.to_markdown()
            elements.append(table_elem)
    
    except Exception as e:
        print(f"Error extracting from DOCX: {e}")
    
    return elements


def _parse_text_structure(content: str) -> List[DocumentElement]:
    """解析文本文件的结构"""
    elements = []
    lines = content.split('\n')
    current_section = None
    current_paragraph = []
    
    for line in lines:
        stripped = line.strip()
        
        if not stripped:
            if current_paragraph:
                elements.append(DocumentElement(
                    content='\n'.join(current_paragraph),
                    section_title=current_section,
                ))
                current_paragraph = []
            continue
        
        if _is_section_header(stripped):
            if current_paragraph:
                elements.append(DocumentElement(
                    content='\n'.join(current_paragraph),
                    section_title=current_section,
                ))
                current_paragraph = []
            
            current_section = stripped
            elements.append(DocumentElement(
                content=stripped,
                type="heading",
                section_title=current_section,
            ))
        else:
            current_paragraph.append(stripped)
    
    if current_paragraph:
        elements.append(DocumentElement(
            content='\n'.join(current_paragraph),
            section_title=current_section,
        ))
    
    return elements


def semantic_chunking(elements: List[DocumentElement], 
                      max_chunk_size: int = 1000,
                      overlap_size: int = 100) -> List[DocumentElement]:
    """语义分块：按段落/章节边界切分，保留结构信息"""
    chunks = []
    current_chunk = []
    current_size = 0
    current_section = None
    
    for elem in elements:
        # 表格单独作为一个块
        if elem.type == "table":
            if current_chunk:
                chunk_text = '\n\n'.join(current_chunk)
                chunks.append(DocumentElement(
                    content=chunk_text,
                    section_title=current_section,
                    metadata={"chunk_type": "semantic", "size": len(chunk_text)}
                ))
                current_chunk = []
                current_size = 0
            
            chunks.append(elem)
            continue
        
        # 标题作为上下文标记
        if elem.type == "heading":
            current_section = elem.content
            continue
        
        # 文本内容
        elem_size = len(elem.content)
        
        if elem_size > max_chunk_size:
            # 大段落需要分割
            if current_chunk:
                chunk_text = '\n\n'.join(current_chunk)
                chunks.append(DocumentElement(
                    content=chunk_text,
                    section_title=current_section,
                    metadata={"chunk_type": "semantic", "size": len(chunk_text)}
                ))
                current_chunk = []
                current_size = 0
            
            sub_chunks = _split_large_text(elem.content, max_chunk_size, overlap_size)
            for sub_chunk in sub_chunks:
                chunks.append(DocumentElement(
                    content=sub_chunk,
                    section_title=current_section,
                    metadata={"chunk_type": "semantic", "size": len(sub_chunk)}
                ))
        
        elif current_size + elem_size > max_chunk_size:
            if current_chunk:
                chunk_text = '\n\n'.join(current_chunk)
                chunks.append(DocumentElement(
                    content=chunk_text,
                    section_title=current_section,
                    metadata={"chunk_type": "semantic", "size": len(chunk_text)}
                ))
            
            # 重叠处理
            if current_chunk and overlap_size > 0:
                overlap_text = _get_overlap_text(current_chunk, overlap_size)
                current_chunk = [overlap_text, elem.content]
                current_size = len(overlap_text) + elem_size
            else:
                current_chunk = [elem.content]
                current_size = elem_size
        else:
            current_chunk.append(elem.content)
            current_size += elem_size
    
    # 保存最后一个块
    if current_chunk:
        chunk_text = '\n\n'.join(current_chunk)
        chunks.append(DocumentElement(
            content=chunk_text,
            section_title=current_section,
            metadata={"chunk_type": "semantic", "size": len(chunk_text)}
        ))
    
    return chunks


def _split_large_text(text: str, max_size: int, overlap: int) -> List[str]:
    """按句子分割大文本"""
    import re
    
    sentences = re.split(r'(?<=[.!?。！？])\s+', text)
    
    chunks = []
    current_chunk = []
    current_size = 0
    
    for sentence in sentences:
        sent_size = len(sentence)
        
        if current_size + sent_size > max_size and current_chunk:
            chunks.append(' '.join(current_chunk))
            
            if overlap > 0:
                overlap_text = ' '.join(current_chunk[-2:]) if len(current_chunk) >= 2 else current_chunk[-1]
                current_chunk = [overlap_text, sentence]
                current_size = len(overlap_text) + sent_size
            else:
                current_chunk = [sentence]
                current_size = sent_size
        else:
            current_chunk.append(sentence)
            current_size += sent_size
    
    if current_chunk:
        chunks.append(' '.join(current_chunk))
    
    return chunks


def _get_overlap_text(chunks: List[str], overlap_size: int) -> str:
    """获取重叠文本"""
    overlap_text = []
    current_size = 0
    
    for text in reversed(chunks):
        if current_size + len(text) <= overlap_size:
            overlap_text.insert(0, text)
            current_size += len(text)
        else:
            remaining = overlap_size - current_size
            if remaining > 0:
                overlap_text.insert(0, text[-remaining:])
            break
    
    return '\n\n'.join(overlap_text)


# 向后兼容的函数
def extract_text_from_pdf(path: Path) -> str:
    try:
        texts: List[str] = []
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages:
                texts.append(page.extract_text() or "")
        joined = "\n".join(texts).strip()
        if joined:
            return joined
    except Exception:
        pass

    reader = PdfReader(str(path))
    pages_text: List[str] = []
    for page in reader.pages:
        pages_text.append(page.extract_text() or "")
    return "\n".join(pages_text).strip()


def extract_text_from_docx(path: Path) -> str:
    doc = DocxDocument(str(path))
    paragraphs = [p.text for p in doc.paragraphs if p.text]
    return "\n".join(paragraphs).strip()


def extract_text_from_xlsx(path: Path) -> str:
    dfs = pd.read_excel(str(path), sheet_name=None, dtype=str)
    lines: List[str] = []
    for sheet_name, df in dfs.items():
        df = df.fillna("")
        for _, row in df.iterrows():
            row_text = ", ".join([str(v) for v in row.tolist() if str(v).strip()])
            if row_text:
                lines.append(f"[{sheet_name}] {row_text}")
    return "\n".join(lines).strip()


def extract_text_from_file(path: Path) -> str:
    mime = detect_mime_type(path)
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        return extract_text_from_pdf(path)
    if suffix == ".docx":
        return extract_text_from_docx(path)
    if suffix == ".xlsx":
        return extract_text_from_xlsx(path)
    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8", errors="ignore")

    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
