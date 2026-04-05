import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings:
    # Core
    PROJECT_NAME: str = "Local Literature RAG Agent"
    API_V1_PREFIX: str = "/api"

    # Security
    SECRET_KEY: str = os.getenv("APP_SECRET_KEY", "change-this-secret-in-production")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "720"))  # 12 hours
    ALGORITHM: str = "HS256"

    # Paths
    DATA_DIR: Path = BASE_DIR / "data"
    UPLOAD_DIR: Path = DATA_DIR / "uploads"
    DB_PATH: Path = DATA_DIR / "app.db"
    CHROMA_DIR: Path = DATA_DIR / "chroma"
    PAPERS_DIR: Path = DATA_DIR / "papers"
    STUDENT_PAPERS_DIR: Path = DATA_DIR / "student_papers"

    # Zotero (data sync)
    # IMPORTANT: Zotero 数据目录必须通过配置提供，不允许在代码中写死。
    # 优先读取环境变量 ZOTERO_DATA_DIR。
    ZOTERO_DATA_DIR: str = os.getenv(
    "ZOTERO_DATA_DIR",
    "C:/Users/Admin/Zotero",  # fallback
    )

    ZOTERO_USER_ID: str | None = os.getenv("ZOTERO_USER_ID")
    ZOTERO_API_KEY: str | None = os.getenv("ZOTERO_API_KEY")
    
    # Embeddings / RAG
    EMBEDDING_MODEL_NAME: str = os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-small-zh-v1.5")
    CHUNK_SIZE: int = int(os.getenv("CHUNK_SIZE", "1000"))  # 语义分块增大块大小
    CHUNK_OVERLAP: int = int(os.getenv("CHUNK_OVERLAP", "100"))
    TOP_K: int = int(os.getenv("TOP_K", "5"))  # 重排序后取top-5
    
    # RAG优化配置
    RERANK_MODEL: str = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-large")  # Cross-Encoder重排序模型
    RETRIEVAL_THRESHOLD: float = float(os.getenv("RETRIEVAL_THRESHOLD", "0.3"))  # 检索相关性阈值，低于此值拒绝回答
    BM25_WEIGHT: float = float(os.getenv("BM25_WEIGHT", "0.5"))  # BM25在RRF融合中的权重
    USE_RERANKER: bool = os.getenv("USE_RERANKER", "true").lower() == "true"  # 是否启用重排序

    # 阿里云百炼 API 配置 - 使用 Qwen3-8B 模型
    # 文档: https://help.aliyun.com/document_detail/2587491.html
    # 优先从 DASHSCOPE_API_KEY 读取（阿里云百炼官方环境变量名）
    # 其次从 LLM_API_KEY 读取（通用环境变量名）
    LLM_API_BASE: str = os.getenv("LLM_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    LLM_API_KEY: str = os.getenv("DASHSCOPE_API_KEY") or os.getenv("LLM_API_KEY", "")
    LLM_MODEL_NAME: str = os.getenv("LLM_MODEL_NAME", "qwen3-8b")
    # 模型调用参数
    MODEL_MAX_LENGTH: int = int(os.getenv("MODEL_MAX_LENGTH", "4096"))
    MODEL_MAX_NEW_TOKENS: int = int(os.getenv("MODEL_MAX_NEW_TOKENS", "2048"))
    MODEL_TEMPERATURE: float = float(os.getenv("MODEL_TEMPERATURE", "0.2"))
    MODEL_USE_FP16: bool = os.getenv("MODEL_USE_FP16", "true").lower() == "true"

    # 兼容旧配置（已废弃，保留用于向后兼容）
    VLLM_API_BASE: str = LLM_API_BASE
    VLLM_API_KEY: str = LLM_API_KEY

    # History
    HISTORY_RETENTION_DAYS: int = int(os.getenv("HISTORY_RETENTION_DAYS", "7"))

    # Default admin
    DEFAULT_ADMIN_USERNAME: str = os.getenv("DEFAULT_ADMIN_USERNAME", "admin")
    DEFAULT_ADMIN_PASSWORD: str = os.getenv("DEFAULT_ADMIN_PASSWORD", "admin123")


settings = Settings()

# 检查阿里云百炼 API Key 是否已配置
if not settings.LLM_API_KEY:
    import warnings
    warnings.warn(
        "阿里云百炼 API Key 未配置！请设置环境变量 DASHSCOPE_API_KEY 或 LLM_API_KEY。"
        "例如: $env:DASHSCOPE_API_KEY='your-api-key' (PowerShell) "
        "或 set DASHSCOPE_API_KEY=your-api-key (CMD)",
        RuntimeWarning
    )

# 创建必要的目录
for path in [
    settings.DATA_DIR,
    settings.UPLOAD_DIR,
    settings.CHROMA_DIR,
    settings.PAPERS_DIR,
    settings.STUDENT_PAPERS_DIR,
]:
    path.mkdir(parents=True, exist_ok=True)