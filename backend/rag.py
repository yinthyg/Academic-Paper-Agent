import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from .config import settings
import chromadb
from chromadb.config import Settings as ChromaSettings
from fastapi import HTTPException
from sentence_transformers import SentenceTransformer, CrossEncoder
from sqlalchemy.orm import Session
from rank_bm25 import BM25Okapi
import numpy as np

from . import models
from .config import settings
from .document_processing import (
    extract_text_from_file,
    extract_structured_content,
    semantic_chunking,
    TableElement,
    DocumentElement,
)


class EmbeddingWrapper:
    def __init__(self, model_name: str):
        self.model = SentenceTransformer(model_name)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self.model.encode(texts, show_progress_bar=False).tolist()

    def embed_query(self, text: str) -> List[float]:
        return self.model.encode([text], show_progress_bar=False)[0].tolist()


_embedding_model: Optional[EmbeddingWrapper] = None


def get_embedding_model() -> EmbeddingWrapper:
    """
    Lazy-load embedding model to avoid crashing app import/startup when model files
    are not available yet in the environment.
    """
    global _embedding_model
    if _embedding_model is not None:
        return _embedding_model
    try:
        model_name = getattr(settings, "EMBEDDING_MODEL_NAME", None)
        if not model_name:
            raise RuntimeError("EMBEDDING_MODEL_NAME is not set")
        _embedding_model = EmbeddingWrapper(model_name)
        return _embedding_model
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Embedding 模型加载失败：{e}. 请检查 EMBEDDING_MODEL_NAME 或离线缓存/模型路径。",
        )

chroma_client = chromadb.PersistentClient(
    path=str(settings.CHROMA_DIR),
    settings=ChromaSettings(allow_reset=True),
)

collection = chroma_client.get_or_create_collection(
    name="literature_chunks",
    metadata={"hnsw:space": "cosine"},
)

# 表格专用集合
table_collection = chroma_client.get_or_create_collection(
    name="literature_tables",
    metadata={"hnsw:space": "cosine"},
)

# BM25索引存储（内存中，定期持久化）
_bm25_index: Optional[BM25Okapi] = None
_bm25_doc_ids: List[str] = []
_bm25_corpus: List[str] = []

# Cross-Encoder重排序模型
_reranker: Optional[CrossEncoder] = None

def get_reranker() -> Optional[CrossEncoder]:
    """Lazy-load重排序模型，支持自动设置镜像源"""
    global _reranker
    if _reranker is not None:
        return _reranker
    
    # 检查是否启用重排序
    if not getattr(settings, "USE_RERANKER", True):
        print("重排序已禁用 (USE_RERANKER=False)")
        return None
    
    try:
        # 自动设置 HuggingFace 镜像（如果未设置）
        import os
        if not os.environ.get("HF_ENDPOINT"):
            os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
            print(f"已自动设置 HF_ENDPOINT={os.environ['HF_ENDPOINT']}")
        else:
            print(f"使用已设置的 HF_ENDPOINT={os.environ['HF_ENDPOINT']}")
        
        # 同时设置 Transformers 的镜像（兼容性）
        if not os.environ.get("HF_HUB_ENDPOINT"):
            os.environ["HF_HUB_ENDPOINT"] = "https://hf-mirror.com"
        
        model_name = getattr(settings, "RERANK_MODEL", "BAAI/bge-reranker-large")
        print(f"正在加载重排序模型: {model_name}...")
        
        _reranker = CrossEncoder(
            model_name,
            max_length=512,
            device="cpu"  # 使用CPU避免CUDA问题
        )
        print(f"重排序模型加载成功: {model_name}")
        return _reranker
    except Exception as e:
        print(f"重排序模型加载失败: {e}")
        print("将使用 BM25+向量混合检索结果，跳过重排序")
        return None


def build_bm25_index():
    """从Chroma构建BM25索引"""
    global _bm25_index, _bm25_doc_ids, _bm25_corpus
    
    try:
        # 获取所有文档
        all_docs = collection.get(include=["documents", "metadatas"])
        if not all_docs or not all_docs.get("documents"):
            return None
        
        _bm25_corpus = all_docs["documents"]
        _bm25_doc_ids = all_docs["ids"]
        
        # 构建BM25索引
        tokenized_corpus = [doc.split() for doc in _bm25_corpus]
        _bm25_index = BM25Okapi(tokenized_corpus)
        
        return _bm25_index
    except Exception as e:
        print(f"BM25索引构建失败: {e}")
        return None


def hybrid_search(query: str, where_filter: Optional[Dict], top_k: int = 20) -> Tuple[List[str], List[Dict], List[float]]:
    """
    混合检索：向量检索 + BM25关键词检索，RRF融合
    
    Returns:
        (documents, metadatas, scores)
    """
    # 1. 向量检索
    query_embedding = get_embedding_model().embed_query(query)
    vector_results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k * 2,  # 获取更多候选
        where=where_filter or None,
        include=["documents", "metadatas", "distances"],
    )
    
    vector_docs = vector_results.get("documents", [[]])[0]
    vector_metas = vector_results.get("metadatas", [[]])[0]
    vector_dists = vector_results.get("distances", [[]])[0] if vector_results.get("distances") else []
    
    # 转换为分数（距离越小分数越高）
    vector_scores = [1.0 / (1.0 + float(d)) for d in vector_dists] if vector_dists else [0.5] * len(vector_docs)
    
    # 2. BM25检索
    bm25 = _bm25_index or build_bm25_index()
    bm25_docs, bm25_metas, bm25_scores = [], [], []
    
    if bm25:
        tokenized_query = query.split()
        bm25_scores_all = bm25.get_scores(tokenized_query)
        
        # 获取top-k
        top_indices = np.argsort(bm25_scores_all)[-top_k * 2:][::-1]
        
        for idx in top_indices:
            if bm25_scores_all[idx] > 0:
                bm25_docs.append(_bm25_corpus[idx])
                # 获取metadata
                doc_id = _bm25_doc_ids[idx]
                bm25_metas.append({"doc_id": doc_id, "bm25_score": float(bm25_scores_all[idx])})
                bm25_scores.append(float(bm25_scores_all[idx]))
    
    # 3. RRF融合 (Reciprocal Rank Fusion)
    k = 60  # RRF常数
    all_items = {}  # id -> {doc, meta, score}
    
    # 添加向量结果
    for i, (doc, meta, score) in enumerate(zip(vector_docs, vector_metas, vector_scores)):
        doc_id = f"vec_{i}"
        rank = i + 1
        rrf_score = 1.0 / (k + rank)
        all_items[doc_id] = {"doc": doc, "meta": meta, "rrf": rrf_score, "source": "vector"}
    
    # 添加BM25结果
    for i, (doc, meta, score) in enumerate(zip(bm25_docs, bm25_metas, bm25_scores)):
        # 检查是否已存在
        found = False
        for key, val in all_items.items():
            if val["doc"] == doc:
                val["rrf"] += 1.0 / (k + i + 1)
                val["source"] = "both"
                found = True
                break
        
        if not found:
            doc_id = f"bm25_{i}"
            rrf_score = 1.0 / (k + i + 1)
            all_items[doc_id] = {"doc": doc, "meta": meta, "rrf": rrf_score, "source": "bm25"}
    
    # 按RRF分数排序
    sorted_items = sorted(all_items.items(), key=lambda x: x[1]["rrf"], reverse=True)[:top_k]
    
    final_docs = [item[1]["doc"] for item in sorted_items]
    final_metas = [item[1]["meta"] for item in sorted_items]
    final_scores = [item[1]["rrf"] for item in sorted_items]
    
    return final_docs, final_metas, final_scores


def rerank_results(query: str, documents: List[str], metadatas: List[Dict], top_k: int = 5) -> Tuple[List[str], List[Dict], List[float]]:
    """
    使用Cross-Encoder重排序
    
    Returns:
        (documents, metadatas, scores) - 只返回top_k
    """
    reranker = get_reranker()
    if reranker is None or len(documents) == 0:
        return documents[:top_k], metadatas[:top_k], [0.5] * min(len(documents), top_k)
    
    # 准备输入
    pairs = [[query, doc] for doc in documents]
    
    # 获取分数
    scores = reranker.predict(pairs)
    
    # 按分数排序
    scored_items = list(zip(documents, metadatas, scores))
    scored_items.sort(key=lambda x: x[2], reverse=True)
    
    # 返回top_k
    top_items = scored_items[:top_k]
    return [item[0] for item in top_items], [item[1] for item in top_items], [item[2] for item in top_items]


def _build_metadata(
    doc: models.Document, 
    chunk_index: int,
    element: Optional[DocumentElement] = None,
    chunk_type: str = "text"
) -> Dict[str, Any]:
    """构建 metadata，确保没有 None 值，包含丰富的结构信息"""
    # 处理可能为 None 的字段
    group_id_val = doc.group_id if doc.group_id is not None else -1
    
    # 处理 created_at
    created_at_val = doc.created_at.isoformat() if doc.created_at else datetime.utcnow().isoformat()
    
    # Heuristic source tag
    src = "upload"
    try:
        zotero_dir = str(getattr(settings, "ZOTERO_DATA_DIR", "") or "").replace("\\", "/").lower()
        doc_path = str(getattr(doc, "path", "") or "").replace("\\", "/").lower()
        if zotero_dir and doc_path.startswith(zotero_dir):
            src = "zotero"
    except Exception:
        src = "upload"

    # 基础元数据
    metadata = {
        "document_id": doc.id,
        "original_name": doc.original_name or "",
        "uploader_id": doc.uploader_id,
        "group_id": group_id_val,
        "is_private": doc.is_private,
        "source": src,
        "chunk_index": chunk_index,
        "created_at": created_at_val,
        "chunk_type": chunk_type,  # text, table, heading
    }
    
    # 添加结构化元数据（如果可用）
    if element:
        if element.page_num:
            metadata["page_num"] = element.page_num
        if element.section_title:
            metadata["section_title"] = element.section_title
        if element.element_id:
            metadata["element_id"] = element.element_id
        if isinstance(element, TableElement):
            metadata["is_table"] = True
            metadata["table_caption"] = element.caption or ""
            # 将列表转换为字符串（ChromaDB 不支持列表类型）
            metadata["table_headers"] = ", ".join(element.headers) if element.headers else ""
            metadata["table_rows"] = len(element.table_data) if element.table_data else 0
        if element.metadata:
            # 规范化 element.metadata 中的所有值（ChromaDB 只接受基本类型）
            for k, v in element.metadata.items():
                if isinstance(v, list):
                    metadata[k] = ", ".join(str(x) for x in v) if v else ""
                elif isinstance(v, dict):
                    metadata[k] = json.dumps(v, ensure_ascii=False)
                elif v is None:
                    metadata[k] = ""
                elif isinstance(v, (str, int, float, bool)):
                    metadata[k] = v
                else:
                    metadata[k] = str(v)
    
    return metadata


def index_document(db: Session, doc: models.Document) -> int:
    """Extract text, split into semantic chunks, embed and store in Chroma. Returns number of chunks.

    改进：
    - 使用语义分块（保留段落/章节边界）
    - 表格单独提取并保留结构化信息
    - 丰富的元数据（page_num, section_title, table_id等）
    
    同时生成论文知识层：
    - 调用 paper_analysis.analyze_paper 生成 paper_profile.json
    - 将分块结果保存为 chunks.json
    - 在 data/papers/{paper_id}/ 下建立工作区目录
    """
    from pathlib import Path

    from .config import settings  # 局部引入避免循环
    from .paper_analysis import analyze_paper

    path = Path(doc.path)
    
    # 使用结构化提取（语义分块）
    try:
        elements = extract_structured_content(path)
        if not elements:
            # 回退到纯文本提取
            text = extract_text_from_file(path)
            if not text.strip():
                raise HTTPException(status_code=400, detail="无法从文档中提取文本内容")
            elements = [DocumentElement(type="text", content=text)]
    except Exception as e:
        print(f"结构化提取失败，回退到纯文本: {e}")
        text = extract_text_from_file(path)
        if not text.strip():
            raise HTTPException(status_code=400, detail="无法从文档中提取文本内容")
        elements = [DocumentElement(type="text", content=text)]
    
    # 语义分块
    chunks = semantic_chunking(
        elements,
        max_chunk_size=settings.CHUNK_SIZE,
        overlap_size=settings.CHUNK_OVERLAP
    )
    
    if not chunks:
        raise HTTPException(status_code=400, detail="分块结果为空")

    # 分离表格和文本块
    text_chunks = []
    table_chunks = []
    
    for i, chunk in enumerate(chunks):
        if chunk.type == "table":
            table_chunks.append((i, chunk))
        else:
            text_chunks.append((i, chunk))
    
    # 索引文本块
    if text_chunks:
        texts = [c.content for _, c in text_chunks]
        embeddings = get_embedding_model().embed_documents(texts)
        ids = [f"doc-{doc.id}-chunk-{i}" for i, _ in text_chunks]
        metadatas = [_build_metadata(doc, i, chunk, "text") for i, chunk in text_chunks]

        collection.add(
            ids=ids,
            documents=texts,
            metadatas=metadatas,
            embeddings=embeddings,
        )
    
    # 索引表格块（单独集合）
    if table_chunks:
        table_texts = [c.content for _, c in table_chunks]
        table_embeddings = get_embedding_model().embed_documents(table_texts)
        table_ids = [f"doc-{doc.id}-table-{i}" for i, _ in table_chunks]
        table_metadatas = [_build_metadata(doc, i, chunk, "table") for i, chunk in table_chunks]
        
        table_collection.add(
            ids=table_ids,
            documents=table_texts,
            metadatas=table_metadatas,
            embeddings=table_embeddings,
        )
        
        # 同时添加到主集合以便统一检索
        collection.add(
            ids=table_ids,
            documents=table_texts,
            metadatas=table_metadatas,
            embeddings=table_embeddings,
        )
    
    # 重建BM25索引
    build_bm25_index()

    # ---------- 论文知识层：Paper Profile & Chunks 存储 ----------
    # 1. 获取或创建 Paper 记录
    paper = (
        db.query(models.Paper)
        .filter(models.Paper.document_id == doc.id)
        .first()
    )
    if paper is None:
        paper = models.Paper(
            document_id=doc.id,
            title=doc.original_name,
            owner_id=doc.uploader_id,
            group_id=doc.group_id,
            file_path=str(path),
        )
        db.add(paper)
        db.commit()
        db.refresh(paper)

    # 2. 构建论文工作区目录
    papers_root = settings.PAPERS_DIR
    paper_dir = papers_root / str(paper.id)
    paper_dir.mkdir(parents=True, exist_ok=True)

    # 3. 保存原始文件副本
    try:
        suffix = path.suffix.lower() or ".pdf"
        original_target = paper_dir / f"original{suffix}"
        if not original_target.exists():
            original_target.write_bytes(path.read_bytes())
    except Exception:
        # 不影响主流程，忽略复制失败
        pass

    # 4. 调用 LLM 生成 paper_profile.json
    try:
        profile = analyze_paper(text)
    except Exception:
        profile = {}

    import json as _json

    profile_path = paper_dir / "paper_profile.json"
    profile_path.write_text(
        _json.dumps(profile, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 5. 保存 chunks.json（只保存纯文本，避免重复 embedding）
    chunks_path = paper_dir / "chunks.json"
    # 将 DocumentElement 对象转换为字典以便 JSON 序列化
    chunks_payload = {
        "chunks": [
            chunk.to_dict() if hasattr(chunk, 'to_dict') else {
                "content": str(chunk),
                "type": "text"
            }
            for chunk in chunks
        ]
    }
    chunks_path.write_text(
        _json.dumps(chunks_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 6. 初始化笔记文件 paper_notes.md（如不存在）
    notes_path = paper_dir / "paper_notes.md"
    if not notes_path.exists():
        notes_path.write_text(f"# 笔记：{doc.original_name}\n\n", encoding="utf-8")

    # 7. 回写 profile_path 等辅助信息
    paper.profile_path = str(profile_path)
    paper.file_path = str(path)
    db.commit()

    return len(chunks)


def delete_document_from_index(doc_id: int) -> None:
    prefix = f"doc-{doc_id}-chunk-"
    # Chroma doesn't support prefix delete directly; fetch ids first
    results = collection.get(
        where={"document_id": doc_id},
        include=["metadatas"],
    )
    if results and results.get("ids"):
        collection.delete(ids=results["ids"])


def build_permission_filter(
    user: models.User,
    scope: str,
    group_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    if user.is_admin or scope == "all":
        # Admins can see all; for normal users "all" means all they have access to,
        # which is enforced at DB/document level, but in vector store we filter by user/group/private
        if user.is_admin:
            return {}
        # user: private or group docs they belong to
        return {
            "$or": [
                {"uploader_id": user.id},
                {"is_private": False},
            ]
        }

    if scope == "private":
        return {"uploader_id": user.id, "is_private": True}

    if scope == "groups":
        if not group_ids:
            raise HTTPException(status_code=400, detail="请选择至少一个群组")
        return {
            "$and": [
                {"group_id": {"$in": group_ids}},
                {"is_private": False},
            ]
        }

    raise HTTPException(status_code=400, detail="未知检索范围")


def expand_query(q: str) -> List[str]:
    q = (q or "").strip()
    if not q:
        return []
    return [
        q,
        f"{q} remote sensing",
        f"{q} deep learning",
        f"{q} survey",
    ]


def classify_query(q: str) -> str:
    q = (q or "").strip()
    if not q:
        return "qa"
    if "方向" in q or "综述" in q or "路线" in q or "总结" in q:
        return "research"
    if "可行吗" in q or "可行性" in q or "feasibility" in q.lower():
        return "feasibility"
    return "qa"


def is_academic_query(q: str) -> bool:
    """
    意图识别：判断是否为学术/文献相关问题
    返回 True: 需要进行 RAG 检索
    返回 False: 普通问候/闲聊，直接自由回答
    """
    q = (q or "").strip().lower()
    if not q:
        return False
    
    # 常见问候语、闲聊关键词
    casual_patterns = [
        "你好", "您好", "hello", "hi", "hey",
        "早上好", "下午好", "晚上好", "good morning", "good afternoon", "good evening",
        "谢谢", "感谢", "thanks", "thank you",
        "再见", "拜拜", "bye", "goodbye",
        "你是谁", "你是什么", "what are you", "who are you",
        "你能做什么", "你可以做什么", "what can you do",
        "介绍一下", "introduce yourself",
        "天气", "今天", "吃饭", "好吗", "怎么样", "在吗", "在嘛",
        "笑话", "故事", "聊天", "闲聊",
    ]
    
    # 如果是纯问候，直接返回 False
    for pattern in casual_patterns:
        if pattern in q:
            # 但如果同时包含学术关键词，仍视为学术问题
            academic_keywords = [
                "论文", "文献", "研究", "方法", "实验", "数据", "结果",
                "遥感", "gis", "地理", "卫星", "图像", "分类", "检测",
                "模型", "算法", "精度", "准确率", "深度学习", "机器学习",
                "cnn", "transformer", "unet", "resnet", "yolo",
                "超分", "分割", "变化检测", "目标检测", "语义分割",
                "paper", "research", "method", "experiment", "dataset",
                "remote sensing", "satellite", "image", "classification",
                "segmentation", "detection", "model", "algorithm",
            ]
            has_academic = any(kw in q for kw in academic_keywords)
            if not has_academic:
                return False
    
    # 短句（少于10字）且没有学术关键词，视为闲聊
    if len(q) < 10:
        academic_keywords = [
            "论文", "文献", "研究", "方法", "实验", "数据", "结果",
            "遥感", "gis", "地理", "卫星", "图像", "分类", "检测",
            "模型", "算法", "精度", "准确率",
            "paper", "research", "method", "experiment",
            "remote sensing", "satellite", "classification",
        ]
        if not any(kw in q for kw in academic_keywords):
            return False
    
    return True

# 统一的系统 Prompt - Top高校遥感博士导师
SYSTEM_PROMPT = """
你是Top高校遥感博士导师，请协助学生完成博士论文。

基本原则：
1. 对于学术/文献相关问题：基于提供的文献资料给出专业、准确的回答，引用来源
2. 对于普通问候、闲聊、与文献无关的问题：直接友好回答，无需引用文献
3. 回答风格：专业、清晰、有条理，适当使用 bullet points

强制引用规则（必须遵守）：
1. 每个事实点、数据、方法描述后必须紧跟引用标记，格式为 [Sec X.X] 或 [Table Y] 或 [Page Z]
2. 具体数值（如准确率、提升幅度、数据集规模）必须原样复制，不得估算或改写
3. 方法名称、模型架构等专有名词必须准确引用来源
4. 如果无法从提供的文献中找到明确证据，必须回答"根据现有文献无法确认"
5. 禁止编造或推测任何未在文献中明确出现的信息

引用格式示例：
- "SatMAE在fMoW数据集上达到了85.2%的准确率 [Sec 4.2, Table 3]"
- "该方法使用Vision Transformer作为骨干网络 [Sec 3.1]"
- "训练集包含712,874张图像 [Table 1]"

如果检索内容不足以回答问题，请严格回答："根据现有文献无法确认，建议查阅原始论文获取准确信息。"
"""


# 保留旧 prompt 名称用于兼容（内容已统一）
RESEARCH_PROMPT = SYSTEM_PROMPT
FEASIBILITY_PROMPT = SYSTEM_PROMPT
DEFAULT_QA_PROMPT = SYSTEM_PROMPT


def split_long_paragraphs(text: str) -> str:
    """
    简单防“文字墙”：对超长行做轻量断句。
    保守策略：仅在超长行中按中文逗号拆分，尽量不破坏 Markdown 表格。
    """
    lines = (text or "").split("\n")
    new_lines: List[str] = []
    for line in lines:
        if len(line) > 120 and "，" in line and ("|" not in line):
            parts = [p.strip() for p in line.split("，") if p.strip()]
            new_lines.extend(parts)
        else:
            new_lines.append(line)
    return "\n".join(new_lines)


def format_response(text: str) -> str:
    """
    简单增强输出格式（防止模型偶尔崩格式）：
    - 保证有一级标题
    - 断开超长段落
    """
    t = (text or "").strip()
    if not t.startswith("#"):
        t = "# 📡 研究分析结果\n\n" + t
    return split_long_paragraphs(t)


def _validate_citations(answer: str, sources: List[Dict[str, Any]]) -> str:
    """
    后处理校验：检查回答中的引用完整性
    
    检查项：
    1. 是否有引用标记（[Page X], [Sec X.X], [Table Y]）
    2. 数值是否有来源支持
    3. 如果没有足够引用，添加警告
    """
    import re
    
    # 检查引用标记
    citation_patterns = [
        r'\[Page\s+\d+\]',
        r'\[Sec\s+[\d.]+\]',
        r'\[Table\s+\w+\]',
        r'\[Fig(?:ure)?\.?\s*\w+\]',
        r'\[Doc\s+\d+\]',
    ]
    
    has_citation = False
    for pattern in citation_patterns:
        if re.search(pattern, answer, re.IGNORECASE):
            has_citation = True
            break
    
    # 检查是否有数值（可能来自幻觉）
    # 简单启发式：百分比、大数字等
    numeric_patterns = [
        r'\d+\.\d+%',  # 百分比
        r'准确率[：:]\s*\d+',  # 准确率
        r'提升[：:]\s*\d+',  # 提升幅度
    ]
    
    has_unsupported_numbers = False
    for pattern in numeric_patterns:
        matches = re.finditer(pattern, answer)
        for match in matches:
            # 检查该数值前后是否有引用
            start = max(0, match.start() - 100)
            end = min(len(answer), match.end() + 100)
            context = answer[start:end]
            
            # 如果上下文中没有引用标记，标记为可疑
            has_nearby_citation = False
            for cit_pattern in citation_patterns:
                if re.search(cit_pattern, context, re.IGNORECASE):
                    has_nearby_citation = True
                    break
            
            if not has_nearby_citation:
                has_unsupported_numbers = True
                break
    
    # 如果没有引用或有无支持的数值，添加警告
    if not has_citation or has_unsupported_numbers:
        warning = "\n\n---\n\n⚠️ **引用警告**：此回答可能缺少完整的文献引用标注。建议人工核对关键数据和事实。"
        answer += warning
    
    return answer


def _load_profile_for_document(db: Session, document_id: int) -> Optional[Dict[str, Any]]:
    paper = (
        db.query(models.Paper)
        .filter(models.Paper.document_id == document_id)
        .first()
    )
    if not paper or not paper.profile_path:
        return None
    try:
        with open(paper.profile_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _paper_summary_from_profile(profile: Dict[str, Any], fallback_title: str = "") -> str:
    bib = profile.get("bibliography", {}) or {}
    title = bib.get("title") or fallback_title or ""
    task_type = profile.get("task_type", "") or ""
    method_type = profile.get("method_type", "") or ""
    method_summary = profile.get("method_summary", "") or profile.get("methods", "") or ""
    innovation = profile.get("method_innovation", "") or ""
    results = profile.get("results_summary", "") or profile.get("core_findings", "") or ""

    return (
        f"论文: {title}\n"
        f"任务: {task_type}\n"
        f"方法: {method_type}\n"
        f"方法核心: {method_summary}\n"
        f"创新: {innovation}\n"
        f"结论: {results}\n"
    ).strip()


def _hybrid_retrieve(
    question: str,
    where_filter: Dict[str, Any],
    top_k: int,
    *,
    prefer_source: Optional[str] = None,
    use_reranker: bool = True,
) -> Tuple[List[str], List[Dict[str, Any]], List[float]]:
    """
    混合检索（完整版）：
    1. 多查询改写
    2. 向量检索 + BM25关键词检索（RRF融合）
    3. Cross-Encoder重排序
    4. 相关性过滤
    
    Returns (documents, metadatas, scores)
    """
    queries = expand_query(question)
    if not queries:
        return [], [], []

    # 粗排：收集候选（每个查询的top结果）
    all_candidates: Dict[str, Tuple[str, Dict, float]] = {}
    
    for q in queries:
        # 使用新的混合检索（向量+BM25）
        docs, metas, scores = hybrid_search(q, where_filter, top_k=20)
        
        for doc_text, meta, score in zip(docs, metas, scores):
            doc_id = meta.get("document_id") if isinstance(meta, dict) else None
            chunk_idx = meta.get("chunk_index") if isinstance(meta, dict) else None
            key = f"{doc_id}:{chunk_idx}"
            
            # 来源偏好加分
            if prefer_source and isinstance(meta, dict):
                if str(meta.get("source") or "").lower() == prefer_source.lower():
                    score += 0.05
            
            # 保留最高分
            prev = all_candidates.get(key)
            if prev is None or score > prev[2]:
                all_candidates[key] = (doc_text, meta, score)
    
    # 粗排结果
    coarse_results = sorted(all_candidates.values(), key=lambda x: x[2], reverse=True)[:20]
    
    if not coarse_results:
        return [], [], []
    
    coarse_docs = [r[0] for r in coarse_results]
    coarse_metas = [r[1] for r in coarse_results]
    coarse_scores = [r[2] for r in coarse_results]
    
    # 精排：Cross-Encoder重排序
    if use_reranker and len(coarse_docs) > 0:
        reranked_docs, reranked_metas, reranked_scores = rerank_results(
            question, coarse_docs, coarse_metas, top_k=top_k
        )
        return reranked_docs, reranked_metas, reranked_scores
    
    # 不使用重排序，直接返回粗排top_k
    return coarse_docs[:top_k], coarse_metas[:top_k], coarse_scores[:top_k]


def rag_query(
    db: Session,
    user: models.User,
    question: str,
    scope: str,
    group_ids: Optional[List[int]] = None,
    top_k: int = 15,
    restrict_sources: Optional[List[str]] = None,
) -> Dict[str, Any]:
    # 0) 意图识别：判断是否为学术/文献相关问题
    needs_rag = is_academic_query(question)
    
    if not needs_rag:
        # 普通问候/闲聊：跳过 RAG，直接自由回答
        system_prompt = SYSTEM_PROMPT.strip()
        user_prompt = f"用户问题：{question}\n\n请友好地回答用户的问题。"
        
        answer = call_llm(system_prompt, user_prompt)
        answer = format_response(answer)
        
        # Save history (无文献来源)
        history = models.ChatHistory(
            user_id=user.id,
            question=question,
            answer=answer,
            sources=json.dumps([], ensure_ascii=False),
        )
        db.add(history)
        db.commit()
        db.refresh(history)
        
        return {"answer": answer, "sources": []}
    
    # 1) Task identify
    task_type = classify_query(question)

    # 2) Retrieval (hybrid search + reranking)
    where_filter = build_permission_filter(user, scope, group_ids)
    prefer_source = None
    if restrict_sources:
        restrict_sources = [str(s).lower() for s in restrict_sources if str(s).strip()]
        if restrict_sources:
            where_filter = {"$and": [where_filter, {"source": {"$in": restrict_sources}}]} if where_filter else {"source": {"$in": restrict_sources}}
            prefer_source = restrict_sources[0]
    
    # 使用新的混合检索（向量+BM25+重排序）
    documents, metadatas, scores = _hybrid_retrieve(
        question, where_filter, top_k=top_k, prefer_source=prefer_source, use_reranker=True
    )

    # 3) 拒绝回答机制：检查检索相关性阈值
    SIMILARITY_THRESHOLD = getattr(settings, "RETRIEVAL_THRESHOLD", 0.3)
    
    if not documents or (scores and max(scores) < SIMILARITY_THRESHOLD):
        # 检索结果不足，拒绝回答
        insufficient_answer = (
            "根据现有文献库无法找到足够相关的信息来回答该问题。\n\n"
            "可能原因：\n"
            "1. 文献库中暂无相关主题的论文\n"
            "2. 问题过于具体，需要更详细的上下文\n"
            "3. 建议尝试使用更通用的关键词重新提问\n\n"
            "[系统提示：此回答基于检索相关性判断自动生成]"
        )
        
        # Save history
        history = models.ChatHistory(
            user_id=user.id,
            question=question,
            answer=insufficient_answer,
            sources=json.dumps([], ensure_ascii=False),
        )
        db.add(history)
        db.commit()
        db.refresh(history)
        
        return {
            "answer": insufficient_answer,
            "sources": [],
            "insufficient_evidence": True,
            "confidence": max(scores) if scores else 0.0,
        }

    # 4) Chunk -> paper aggregation
    paper_map: Dict[int, List[str]] = {}
    sources: List[Dict[str, Any]] = []
    for doc, meta, score in zip(documents, metadatas, scores):
        doc_id = meta.get("document_id")
        if doc_id is not None:
            paper_map.setdefault(int(doc_id), []).append(str(doc))
        
        # 丰富来源信息
        source_info = {
            "document_id": meta.get("document_id"),
            "original_name": meta.get("original_name"),
            "chunk_index": meta.get("chunk_index"),
            "page_num": meta.get("page_num"),
            "section_title": meta.get("section_title"),
            "element_id": meta.get("element_id"),
            "is_table": meta.get("chunk_type") == "table",
            "table_caption": meta.get("table_caption"),
            "relevance_score": float(score),
        }
        sources.append(source_info)

    # 5) Paper profile injection with rich metadata
    context_parts: List[str] = []
    for doc_id, chunks in paper_map.items():
        profile = _load_profile_for_document(db, doc_id)
        
        # 获取该文档的元数据
        doc_metas = [m for m in metadatas if m.get("document_id") == doc_id]
        doc_name = doc_metas[0].get("original_name") if doc_metas else ""
        
        # 构建引用信息
        citation_info = []
        for m in doc_metas:
            if m.get("page_num"):
                citation_info.append(f"Page {m.get('page_num')}")
            if m.get("section_title"):
                citation_info.append(m.get("section_title"))
        
        citation_str = ", ".join(set(citation_info)) if citation_info else ""
        
        if profile:
            # 组合profile和引用信息
            profile_text = _paper_summary_from_profile(profile, fallback_title=doc_name)
            if citation_str:
                profile_text += f"\n[引用位置: {citation_str}]"
            context_parts.append(profile_text)
        else:
            # Fallback: take top-3 chunks with citation hints
            chunk_text = "\n".join(chunks[:3])
            if citation_str:
                chunk_text += f"\n[引用位置: {citation_str}]"
            context_parts.append(chunk_text)

    context_text = "\n\n---\n\n".join(context_parts) if context_parts else "（未检索到相关内容）"

    # 6) Task-aware prompt with citation enforcement
    system_prompt = SYSTEM_PROMPT.strip()
    
    citation_instruction = """
重要提醒：
- 每个事实点后必须标注引用来源，格式：[Page X] 或 [Sec X.X] 或 [Table Y]
- 数值必须原样复制，禁止估算
- 如果某信息无法确认来源，必须说明"根据现有文献无法确认"
"""

    if task_type == "research":
        user_prompt = f"""用户问题：{question}

可用的论文结构化摘要/片段如下：
{context_text}

{citation_instruction}

请基于文献资料，帮学生建立研究认知并提供研究方向。确保每个关键信息都有明确的引用标注。"""
    elif task_type == "feasibility":
        user_prompt = f"""研究想法：{question}

可用的论文结构化摘要/片段如下：
{context_text}

{citation_instruction}

请基于文献资料，评估该研究想法的可行性。确保每个评估依据都有明确的引用标注。"""
    else:
        user_prompt = f"""用户问题：{question}

可用的论文结构化摘要/片段如下：
{context_text}

{citation_instruction}

请基于文献资料，给出专业、准确的回答。
如果无法从文献中获得答案，请严格回答："根据现有文献无法确认，建议查阅原始论文获取准确信息。"""

    answer = call_llm(system_prompt, user_prompt)
    
    # 7) 后处理：校验引用完整性
    answer = _validate_citations(answer, sources)
    answer = format_response(answer)

    # Save history
    history = models.ChatHistory(
        user_id=user.id,
        question=question,
        answer=answer,
        sources=json.dumps(sources, ensure_ascii=False),
    )
    db.add(history)
    db.commit()
    db.refresh(history)

    return {"answer": answer, "sources": sources}


async def rag_query_stream(
    db: Session,
    user: models.User,
    question: str,
    scope: str,
    group_ids: Optional[List[int]] = None,
    top_k: int = 15,
    restrict_sources: Optional[List[str]] = None,
):
    """流式版本的 RAG 查询，实时生成回答。
    
    Yields:
        dict: {"type": "chunk", "content": str} 或 {"type": "sources", "data": list}
    """
    # 0) 意图识别
    needs_rag = is_academic_query(question)
    
    if not needs_rag:
        # 普通问候/闲聊：直接流式生成回答
        system_prompt = SYSTEM_PROMPT.strip()
        user_prompt = f"用户问题：{question}\n\n请友好地回答用户的问题。"
        
        full_answer = ""
        async for chunk in call_llm_stream(system_prompt, user_prompt):
            full_answer += chunk
            yield {"type": "chunk", "content": chunk}
        
        # Save history
        history = models.ChatHistory(
            user_id=user.id,
            question=question,
            answer=full_answer,
            sources=json.dumps([], ensure_ascii=False),
        )
        db.add(history)
        db.commit()
        db.refresh(history)
        
        yield {"type": "sources", "data": []}
        return
    
    # 1) Task identify
    task_type = classify_query(question)

    # 2) Retrieval (rewrite + vector + dedup)
    where_filter = build_permission_filter(user, scope, group_ids)
    prefer_source = None
    if restrict_sources:
        restrict_sources = [str(s).lower() for s in restrict_sources if str(s).strip()]
        if restrict_sources:
            where_filter = {"$and": [where_filter, {"source": {"$in": restrict_sources}}]} if where_filter else {"source": {"$in": restrict_sources}}
            prefer_source = restrict_sources[0]
    documents, metadatas, _ = _hybrid_retrieve(question, where_filter, top_k=top_k, prefer_source=prefer_source)

    # 3) Chunk -> paper aggregation
    paper_map: Dict[int, List[str]] = {}
    sources: List[Dict[str, Any]] = []
    for doc, meta in zip(documents, metadatas):
        doc_id = meta.get("document_id")
        if doc_id is not None:
            paper_map.setdefault(int(doc_id), []).append(str(doc))
        sources.append(
            {
                "document_id": meta.get("document_id"),
                "original_name": meta.get("original_name"),
                "chunk_index": meta.get("chunk_index"),
            }
        )

    # 4) Paper profile injection
    context_parts: List[str] = []
    for doc_id, chunks in paper_map.items():
        profile = _load_profile_for_document(db, doc_id)
        if profile:
            doc_name = next((m.get("original_name") for m in metadatas if m.get("document_id") == doc_id), "") or ""
            context_parts.append(_paper_summary_from_profile(profile, fallback_title=doc_name))
        else:
            context_parts.append("\n".join(chunks[:3]))

    context_text = "\n\n---\n\n".join(context_parts) if context_parts else "（未检索到相关内容）"

    # 5) Task-aware prompt
    system_prompt = SYSTEM_PROMPT.strip()
    if task_type == "research":
        user_prompt = f"用户问题：{question}\n\n可用的论文结构化摘要/片段如下：\n{context_text}\n\n请基于文献资料，帮学生建立研究认知并提供研究方向。"
    elif task_type == "feasibility":
        user_prompt = f"研究想法：{question}\n\n可用的论文结构化摘要/片段如下：\n{context_text}\n\n请基于文献资料，评估该研究想法的可行性。"
    else:
        user_prompt = (
            f"用户问题：{question}\n\n"
            f"可用的论文结构化摘要/片段如下：\n{context_text}\n\n"
            "请基于文献资料，给出专业、准确的回答。如果无法从文献中获得答案，请说明：insufficient evidence in literature database"
        )

    # 6) 流式生成回答
    full_answer = ""
    async for chunk in call_llm_stream(system_prompt, user_prompt):
        full_answer += chunk
        yield {"type": "chunk", "content": chunk}

    # 7) Save history
    history = models.ChatHistory(
        user_id=user.id,
        question=question,
        answer=full_answer,
        sources=json.dumps(sources, ensure_ascii=False),
    )
    db.add(history)
    db.commit()
    db.refresh(history)
    
    # 发送来源信息
    yield {"type": "sources", "data": sources}


def rag_compare(
    db: Session,
    user: models.User,
    question: str,
    document_ids: List[int],
    top_k: int = 15,
    restrict_sources: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not document_ids:
        raise HTTPException(status_code=400, detail="请至少选择一篇文献")

    # Verify user permission at DB level
    docs = (
        db.query(models.Document)
        .filter(models.Document.id.in_(document_ids))
        .all()
    )
    allowed_ids: List[int] = []
    for d in docs:
        if user.is_admin:
            allowed_ids.append(d.id)
        elif d.uploader_id == user.id:
            allowed_ids.append(d.id)
        elif not d.is_private:
            allowed_ids.append(d.id)
    if not allowed_ids:
        raise HTTPException(status_code=403, detail="没有权限访问所选文献")

    # Task identify (compare is usually research-like)
    task_type = classify_query(question)

    where_filter: Dict[str, Any] = {"document_id": {"$in": allowed_ids}}
    prefer_source = None
    if restrict_sources:
        restrict_sources = [str(s).lower() for s in restrict_sources if str(s).strip()]
        if restrict_sources:
            where_filter = {"$and": [where_filter, {"source": {"$in": restrict_sources}}]}
            prefer_source = restrict_sources[0]
    documents, metadatas, _ = _hybrid_retrieve(question, where_filter, top_k=top_k, prefer_source=prefer_source)

    # Aggregate by paper
    paper_map: Dict[int, List[str]] = {}
    for doc_text, meta in zip(documents, metadatas):
        doc_id = meta.get("document_id")
        if doc_id is not None:
            paper_map.setdefault(int(doc_id), []).append(str(doc_text))

    compare_context_parts: List[str] = []
    for doc_id in allowed_ids:
        doc = next((d for d in docs if d.id == doc_id), None)
        if not doc:
            continue
        profile = _load_profile_for_document(db, doc_id)
        if profile:
            compare_context_parts.append(_paper_summary_from_profile(profile, fallback_title=doc.original_name))
        else:
            compare_context_parts.append("\n".join(paper_map.get(doc_id, [])[:3]) or "（未检索到该文献的相关内容）")

    context_text = "\n\n---\n\n".join(compare_context_parts) if compare_context_parts else "（未检索到相关内容）"

    system_prompt = SYSTEM_PROMPT.strip()
    if task_type == "feasibility":
        user_prompt = f"研究想法：{question}\n\n可用的论文结构化摘要/片段如下：\n{context_text}\n\n请基于文献资料，评估该研究想法的可行性。"
    else:
        user_prompt = f"用户问题：{question}\n\n可用的论文结构化摘要/片段如下：\n{context_text}\n\n请基于文献资料，进行对比分析并给出回答。"

    answer = call_llm(system_prompt, user_prompt)
    answer = format_response(answer)
    answer = format_response(answer)

    sources = [
        {
            "document_id": meta.get("document_id"),
            "original_name": meta.get("original_name"),
            "chunk_index": meta.get("chunk_index"),
        }
        for meta in metadatas
    ]

    history = models.ChatHistory(
        user_id=user.id,
        question=f"[对比问答]{question}",
        answer=answer,
        sources=json.dumps(sources, ensure_ascii=False),
    )
    db.add(history)
    db.commit()
    db.refresh(history)

    return {"answer": answer, "sources": sources}


def cleanup_history(db: Session) -> int:
    """Delete history older than retention days. Returns number of deleted records."""
    cutoff = datetime.utcnow() - timedelta(days=settings.HISTORY_RETENTION_DAYS)
    q = db.query(models.ChatHistory).filter(models.ChatHistory.created_at < cutoff)
    count = q.count()
    q.delete(synchronize_session=False)
    db.commit()
    return count


def paper_context_chat(
    db: Session,
    user: models.User,
    paper_id: int,
    question: str,
    top_k: int = settings.TOP_K,
) -> Dict[str, Any]:
    """单篇论文工作区对话：Profile + Chroma 检索上下文"""
    paper = db.query(models.Paper).get(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="论文不存在")

    # 权限校验：基于对应 Document
    doc = db.query(models.Document).get(paper.document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文献不存在")
    if (not user.is_admin) and (doc.uploader_id != user.id and doc.is_private):
        raise HTTPException(status_code=403, detail="无权访问该论文")

    # 读取 profile.json（结构化摘要）
    profile_summary = ""
    if paper.profile_path:
        try:
            with open(paper.profile_path, "r", encoding="utf-8") as f:
                profile = json.load(f)
            bib = profile.get("bibliography", {}) or {}
            title = bib.get("title") or paper.title or ""
            authors = bib.get("authors") or ""
            year = bib.get("year") or ""
            core = profile.get("core_findings", "") or ""
            methods = profile.get("methods", "") or ""
            scientific_problem = profile.get("scientific_problem", "") or ""
            profile_summary = "\n".join(
                [
                    f"标题: {title}" if title else "",
                    f"作者: {authors}" if authors else "",
                    f"年份: {year}" if year else "",
                    f"科学问题: {scientific_problem}" if scientific_problem else "",
                    f"方法: {methods}" if methods else "",
                    f"核心发现: {core}" if core else "",
                ]
            ).strip()
        except Exception:
            profile_summary = ""

    # Chroma 中仅检索该文献的相关 chunk
    query_embedding = get_embedding_model().embed_query(question)
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where={"document_id": paper.document_id},
    )

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    context_parts: List[str] = []
    sources: List[Dict[str, Any]] = []
    for doc_text, meta in zip(documents, metadatas):
        context_parts.append(
            f"[{meta.get('original_name')} - 块 {meta.get('chunk_index')}] {doc_text}"
        )
        sources.append(
            {
                "document_id": meta.get("document_id"),
                "original_name": meta.get("original_name"),
                "chunk_index": meta.get("chunk_index"),
            }
        )
    context_text = "\n\n".join(context_parts) if context_parts else "（未检索到相关内容）"

    system_prompt = SYSTEM_PROMPT.strip()

    user_prompt = (
        f"论文结构化摘要：\n{profile_summary or '（无摘要）'}\n\n"
        f"与问题相关的原文片段：\n{context_text}\n\n"
        f"用户问题：{question}\n\n"
        "请结合摘要和原文片段进行回答，如无法从中得到答案请直说。"
    )

    answer = call_llm(system_prompt, user_prompt)

    history = models.ChatHistory(
        user_id=user.id,
        question=f"[论文工作区]{question}",
        answer=answer,
        sources=json.dumps(sources, ensure_ascii=False),
    )
    db.add(history)
    db.commit()
    db.refresh(history)

    return {"answer": answer, "sources": sources}


def paper_compare_chat(
    db: Session,
    user: models.User,
    paper_ids: List[int],
    question: str,
    top_k: int = settings.TOP_K,
) -> Dict[str, Any]:
    """多论文对比：Profile + 分论文的 Chroma 检索"""
    if not paper_ids:
        raise HTTPException(status_code=400, detail="请至少选择一篇论文")

    papers = db.query(models.Paper).filter(models.Paper.id.in_(paper_ids)).all()
    if not papers:
        raise HTTPException(status_code=404, detail="未找到论文")

    # 映射 paper -> document 并做权限校验
    paper_docs: Dict[int, models.Document] = {}
    allowed_paper_ids: List[int] = []
    for p in papers:
        doc = db.query(models.Document).get(p.document_id)
        if not doc:
            continue
        if user.is_admin or (doc.uploader_id == user.id) or (not doc.is_private):
            paper_docs[p.id] = doc
            allowed_paper_ids.append(p.id)
    if not allowed_paper_ids:
        raise HTTPException(status_code=403, detail="没有权限访问所选论文")

    # 读取 Profile 摘要
    profile_summaries: Dict[int, str] = {}
    for p in papers:
        if p.id not in allowed_paper_ids or not p.profile_path:
            continue
        try:
            with open(p.profile_path, "r", encoding="utf-8") as f:
                profile = json.load(f)
            bib = profile.get("bibliography", {}) or {}
            title = bib.get("title") or p.title or ""
            authors = bib.get("authors") or ""
            year = bib.get("year") or ""
            methods = profile.get("methods", "") or ""
            core = profile.get("core_findings", "") or ""
            scientific_problem = profile.get("scientific_problem", "") or ""
            summary = "\n".join(
                [
                    f"标题: {title}" if title else "",
                    f"作者: {authors}" if authors else "",
                    f"年份: {year}" if year else "",
                    f"科学问题: {scientific_problem}" if scientific_problem else "",
                    f"方法: {methods}" if methods else "",
                    f"核心发现: {core}" if core else "",
                ]
            ).strip()
            profile_summaries[p.id] = summary
        except Exception:
            profile_summaries[p.id] = ""

    # 在向量库中按 document_id 范围检索
    query_embedding = get_embedding_model().embed_query(question)
    doc_ids = [paper_docs[pid].id for pid in allowed_paper_ids]
    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where={"document_id": {"$in": doc_ids}},
    )

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    grouped_chunks: Dict[int, List[str]] = {}
    for doc_text, meta in zip(documents, metadatas):
        doc_id = meta.get("document_id")
        if doc_id is None:
            continue
        # 反查 paper_id
        pid = next(
            (p_id for p_id, d in paper_docs.items() if d.id == doc_id),
            None,
        )
        if pid is None:
            continue
        label = f"[{meta.get('original_name')} - 块 {meta.get('chunk_index')}] {doc_text}"
        grouped_chunks.setdefault(pid, []).append(label)

    # 构造多论文对比上下文
    compare_parts: List[str] = []
    for pid in allowed_paper_ids:
        doc = paper_docs[pid]
        profile_text = profile_summaries.get(pid, "") or "（无结构化摘要）"
        chunks_text = (
            "\n".join(grouped_chunks.get(pid, []))
            if grouped_chunks.get(pid)
            else "（未检索到该论文的相关内容）"
        )
        compare_parts.append(
            f"论文ID {pid} - 《{doc.original_name}》\n"
            f"[结构化摘要]\n{profile_text}\n\n[相关原文片段]\n{chunks_text}\n"
        )

    context_text = "\n\n".join(compare_parts)

    system_prompt = SYSTEM_PROMPT.strip()

    user_prompt = (
        f"用户问题：{question}\n\n"
        f"以下是多篇论文的摘要和相关片段：\n{context_text}\n\n"
        "请基于文献资料，清晰指出各论文在方法、数据、结果上的相同点和差异点，并给出原因分析。"
    )

    answer = call_llm(system_prompt, user_prompt)

    sources = [
        {
            "document_id": meta.get("document_id"),
            "original_name": meta.get("original_name"),
            "chunk_index": meta.get("chunk_index"),
        }
        for meta in metadatas
    ]

    history = models.ChatHistory(
        user_id=user.id,
        question=f"[论文对比]{question}",
        answer=answer,
        sources=json.dumps(sources, ensure_ascii=False),
    )
    db.add(history)
    db.commit()
    db.refresh(history)

    return {"answer": answer, "sources": sources}


def call_llm(system_prompt: str, user_prompt: str) -> str:
    """Call 阿里云百炼 API (Qwen3-8B 模型) - 非流式版本.
    
    使用 OpenAI 兼容模式调用阿里云百炼 API。
    文档: https://help.aliyun.com/document_detail/2587491.html
    """
    import openai

    openai_client = openai.OpenAI(
        base_url=settings.LLM_API_BASE,
        api_key=settings.LLM_API_KEY,
    )

    # 使用配置中的模型名称 (默认 qwen3-8b)
    model_name = settings.LLM_MODEL_NAME
    
    try:
        resp = openai_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=2048,
            extra_body={"enable_thinking": False},  # Qwen3-8B 非流式调用需要此参数
        )
        return resp.choices[0].message.content.strip()
    except Exception as e:
        print(f"阿里云百炼 API 调用失败: {e}")
        return f"生成回答时出错: {str(e)}"


async def call_llm_stream(system_prompt: str, user_prompt: str):
    """Call 阿里云百炼 API (Qwen3-8B 模型) - 流式版本.
    
    使用 OpenAI 兼容模式流式调用阿里云百炼 API。
    文档: https://help.aliyun.com/document_detail/2587491.html
    
    Yields:
        str: 每个文本块
    """
    import openai
    
    openai_client = openai.OpenAI(
        base_url=settings.LLM_API_BASE,
        api_key=settings.LLM_API_KEY,
    )

    model_name = settings.LLM_MODEL_NAME
    
    try:
        stream = openai_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=2048,
            stream=True,  # 启用流式输出
            extra_body={"enable_thinking": False},
        )
        
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
    except Exception as e:
        print(f"阿里云百炼 API 流式调用失败: {e}")
        yield f"生成回答时出错: {str(e)}"