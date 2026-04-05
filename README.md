# 本地文献智能体知识库（多用户 / 群组共享 / RAG 问答）

本项目在本地（优先 Windows）运行，为实验室/课题组提供一个**本地文献知识库 + 研究对话助手**：支持文献上传入库、RAG 问答、多文献对比、学生写作工作区、管理员后台等。

**核心特性**：
- 智能分块：保留表格结构，语义分块
- 混合检索：向量 + BM25 + Cross-Encoder 重排序
- 强制引用：每个事实必须标注来源 [Page X] / [Table Y]
- 拒绝回答：检索不足时明确提示，杜绝幻觉
- 流式输出：实时打字机效果，支持打断

默认管理员账号：**admin / admin123**（首次启动自动创建）。

---

## 目录

1. [项目架构](#项目架构)
2. [技术栈](#技术栈)
3. [目录结构](#目录结构)
4. [从零开始部署](#从零开始部署)
5. [RAG 架构详解](#rag-架构详解)
6. [配置说明](#配置说明)
7. [验证测试](#验证测试)
8. [常见问题](#常见问题)

---

## 项目架构

### 整体架构

```
┌─────────────────────────────────────────────────────────────────┐
│                         用户层 (Frontend)                        │
├─────────────────────────────────────────────────────────────────┤
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │
│  │ Research     │  │ Student      │  │ Admin        │          │
│  │ Copilot      │  │ Workspace    │  │ Dashboard    │          │
│  │ (RAG问答)    │  │ (论文写作)   │  │ (管理后台)   │          │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘          │
│         │                 │                 │                  │
│         └─────────────────┴─────────────────┘                  │
│                           │                                     │
│                    ┌──────┴───────┐                            │
│                    │  FigmaUI     │  Vite + React 18            │
│                    │  (React)     │  Tailwind CSS + Radix UI    │
│                    └──────┬───────┘                            │
└───────────────────────────┼─────────────────────────────────────┘
                            │ HTTP/HTTPS
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                         服务层 (Backend)                         │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────────────────┐   │
│  │                    FastAPI (Python)                      │   │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     │   │
│  │  │ Auth        │  │ Documents   │  │ RAG Engine  │     │   │
│  │  │ (JWT/OAuth2)│  │ (Upload/CRUD)│  │ (检索/生成) │     │   │
│  │  └─────────────┘  └─────────────┘  └──────┬──────┘     │   │
│  │                                           │            │   │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────┴─────┐      │   │
│  │  │ Chat        │  │ Student     │  │ Admin       │      │   │
│  │  │ (SSE流式)   │  │ Papers      │  │ Dashboard   │      │   │
│  │  └─────────────┘  └─────────────┘  └─────────────┘      │   │
│  └─────────────────────────────────────────────────────────┘   │
│                           │                                     │
│  ┌────────────────────────┴──────────────────────────────┐      │
│  │              RAG Pipeline (详细见下文)                 │      │
│  │  1. 结构化提取 → 2. 语义分块 → 3. 双索引            │      │
│  │  4. 混合检索 → 5. RRF融合 → 6. Cross-Encoder重排序    │      │
│  │  7. 强制引用Prompt → 8. 流式生成 → 9. 后处理校验      │      │
│  └────────────────────────────────────────────────────────┘      │
└─────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                         数据层 (Data Layer)                        │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐              │
│  │ SQLite      │  │ ChromaDB    │  │ File System │              │
│  │ (app.db)    │  │ (向量库)     │  │ (uploads)   │              │
│  │             │  │             │  │             │              │
│  │ - Users     │  │ - literature│  │ - PDF/DOCX  │              │
│  │ - Documents │  │   _chunks   │  │ - XLSX/TXT  │              │
│  │ - Papers    │  │ - literature│  │ - profiles  │              │
│  │ - ChatHistory│  │   _tables   │  │ - chunks.json│             │
│  └─────────────┘  └─────────────┘  └─────────────┘              │
└─────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────┐
│                      外部服务 (External Services)                 │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────────────────┐   │
│  │              阿里云百炼 API (DashScope)                  │   │
│  │  ┌─────────────────────────────────────────────────┐     │   │
│  │  │  LLM: Qwen3-8B (OpenAI Compatible)              │     │   │
│  │  │  - 流式输出 (stream=True)                       │     │   │
│  │  │  - 强制引用生成                                 │     │   │
│  │  │  - 拒绝回答判断                                 │     │   │
│  │  └─────────────────────────────────────────────────┘     │   │
│  └─────────────────────────────────────────────────────────┘   │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │              HuggingFace (模型下载)                      │   │
│  │  - BAAI/bge-small-zh-v1.5 (Embedding)                   │   │
│  │  - BAAI/bge-reranker-large (Cross-Encoder)              │   │
│  │  (通过 hf-mirror.com 镜像访问)                          │   │
│  └─────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

### RAG Pipeline 详细架构

```
用户查询
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 0: 意图识别 (Intent Classification)                        │
│  - 判断是否为学术问题（问候/闲聊直接回答）                      │
│  - 分类：research / feasibility / qa                            │
└─────────────────────────────────────────────────────────────────┘
    │ (学术问题)
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 1: 查询扩展 (Query Expansion)                            │
│  - 原始查询: "SatMAE表现"                                       │
│  - 扩展: ["SatMAE", "SatMAE remote sensing", "SatMAE deep learning"]│
└─────────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 2: 混合检索 (Hybrid Retrieval)                           │
│  ┌─────────────────────┐  ┌─────────────────────┐                │
│  │   向量检索          │  │   BM25关键词检索     │                │
│  │   (ChromaDB)        │  │   (rank_bm25)       │                │
│  │                     │  │                     │                │
│  │  - 语义相似度       │  │  - 精确匹配          │                │
│  │  - Top-40 候选      │  │  - 专有名词敏感      │                │
│  │  - 余弦相似度       │  │  - 数字/缩写敏感     │                │
│  └──────────┬──────────┘  └──────────┬──────────┘                │
│             │                      │                             │
│             └──────────┬───────────┘                             │
│                        ▼                                         │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │  RRF融合 (Reciprocal Rank Fusion)                          │  │
│  │  score = 1/(k + rank_vector) + 1/(k + rank_bm25)            │  │
│  │  k=60, 双重来源加分                                         │  │
│  └────────────────────────┬────────────────────────────────────┘  │
│                           │                                      │
│                           ▼                                      │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │  Top-20 粗排结果                                             │  │
│  └────────────────────────┬────────────────────────────────────┘  │
└─────────────────────────┼──────────────────────────────────────┘
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 3: 重排序 (Reranking)                                     │
│  Cross-Encoder: BAAI/bge-reranker-large                         │
│  - 查询-文档对相关性打分                                         │
│  - 比双塔模型更精确                                              │
│  - Top-20 → Top-5                                               │
└─────────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 4: 拒绝判断 (Rejection Check)                            │
│  - 最高相关性分数 < 0.3 ?                                        │
│  - 是 → 返回 "insufficient_evidence"                           │
│  - 否 → 继续生成                                                 │
└─────────────────────────────────────────────────────────────────┘
    │ (通过)
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 5: 上下文构建 (Context Building)                          │
│  - 论文 Profile 注入 (标题/方法/结论)                           │
│  - 引用位置标注 [Page X] / [Sec X.X] / [Table Y]                │
│  - 表格 Markdown 格式保留                                        │
└─────────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 6: 强制引用生成 (Citation-Forced Generation)               │
│  LLM: Qwen3-8B via 阿里云百炼                                   │
│  Prompt约束:                                                     │
│  - 每个事实后必须紧跟 [Page X] / [Table Y]                       │
│  - 数值必须原样复制，禁止估算                                    │
│  - 无来源则回答"根据现有文献无法确认"                           │
│  - 禁止编造任何信息                                              │
│  stream=True (流式输出)                                          │
└─────────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 7: 后处理校验 (Post-processing Validation)                 │
│  - 检查引用标记存在性                                            │
│  - 检查数值是否有附近引用                                        │
│  - 缺失则添加警告: "⚠️ 引用警告：建议人工核对"                  │
└─────────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  阶段 8: 流式输出 (Streaming Output)                             │
│  SSE (Server-Sent Events) → 前端实时显示                         │
│  - 打字机效果，逐字出现                                          │
│  - 支持 Markdown/LaTeX/代码高亮                                │
│  - 引用锚点可点击跳转                                            │
└─────────────────────────────────────────────────────────────────┘
```

---

## 技术栈

### 前端

| 技术 | 版本 | 用途 |
|------|------|------|
| React | 18.3.1 | UI框架 |
| TypeScript | 5.x | 类型安全 |
| Vite | 6.x | 构建工具 |
| Tailwind CSS | 4.x | 样式系统 |
| Radix UI | 1.x | 组件库 |
| React Router | 7.x | 路由管理 |
| react-markdown | 9.x | Markdown渲染 |
| remark-math | 6.x | LaTeX公式支持 |
| rehype-katex | 7.x | KaTeX渲染 |
| rehype-highlight | 7.x | 代码高亮 |
| copy-to-clipboard | 3.x | 复制功能 |

### 后端

| 技术 | 版本 | 用途 |
|------|------|------|
| FastAPI | 0.115.x | Web框架 |
| SQLAlchemy | 2.x | ORM |
| SQLite | 3.x | 数据库 |
| ChromaDB | 0.6.x | 向量数据库 |
| SentenceTransformers | 3.x | 嵌入模型 |
| rank_bm25 | 0.2.x | BM25关键词检索 |
| unstructured | 0.22.x | 文档结构化提取 |
| pdfplumber | 0.11.x | PDF解析 |
| python-docx | 1.x | DOCX解析 |
| pandas | 2.x | XLSX解析 |
| openai | 1.x | 阿里云百炼API客户端 |

### 模型

| 模型 | 来源 | 用途 |
|------|------|------|
| BAAI/bge-small-zh-v1.5 | HuggingFace | 文本嵌入 (Embedding) |
| BAAI/bge-reranker-large | HuggingFace | 重排序 (Cross-Encoder) |
| Qwen3-8B | 阿里云百炼 | 大语言模型 (LLM) |

---

## 目录结构

```
D:\agent_litkb\
├── backend\                          # FastAPI 后端
│   ├── __init__.py
│   ├── main.py                        # 主入口，API路由
│   ├── config.py                      # 配置项 (数据库/模型/API)
│   ├── models.py                      # SQLAlchemy 数据模型
│   ├── schemas.py                     # Pydantic 请求/响应模型
│   ├── auth.py                        # JWT认证逻辑
│   ├── database.py                    # 数据库连接
│   ├── rag.py                         # RAG核心引擎
│   │                                  # - 语义分块
│   │                                  # - 混合检索 (向量+BM25)
│   │                                  # - RRF融合
│   │                                  # - Cross-Encoder重排序
│   │                                  # - 强制引用Prompt
│   │                                  # - 拒绝回答机制
│   ├── document_processing.py         # 文档结构化提取
│   │                                  # - PDF/DOCX/TXT解析
│   │                                  # - 表格提取 (TableElement)
│   │                                  # - 语义分块
│   ├── paper_analysis.py              # 论文结构化分析
│   ├── agent.py                       # Research Agent
│   ├── mentor_agent.py                # AI导师Agent
│   ├── tools.py                       # 工具函数
│   ├── response_validator.py          # 响应校验
│   ├── student_papers.py              # 学生论文管理
│   ├── zotero_sync.py                 # Zotero同步
│   ├── zotero_import.py               # Zotero导入
│   ├── paper_search.py                # 论文搜索
│   └── workspace_export.py            # 工作区导出
│
├── figmaUI\                           # React前端
│   ├── src\
│   │   └── app\
│   │       ├── pages\                 # 页面组件
│   │       │   ├── research-copilot.tsx
│   │       │   ├── student-workspace.tsx
│   │       │   ├── login.tsx
│   │       │   └── admin-dashboard.tsx
│   │       ├── components\            # 可复用组件
│   │       │   ├── chat-area-new.tsx  # 聊天区域 (流式/引用)
│   │       │   ├── markdown-message.tsx # Markdown渲染
│   │       │   ├── conversations-sidebar-new.tsx
│   │       │   ├── paper-explorer-new.tsx
│   │       │   ├── student-papers-sidebar-new.tsx
│   │       │   ├── paper-editor-new.tsx
│   │       │   ├── ai-mentor-new.tsx
│   │       │   └── ui\               # Radix UI组件
│   │       ├── lib\                   # 工具库
│   │       │   ├── api.ts             # API客户端
│   │       │   └── auth-context.tsx   # 认证上下文
│   │       ├── App.tsx
│   │       └── routes.tsx
│   ├── package.json
│   ├── vite.config.ts
│   └── index.html
│
├── data\                              # 数据目录 (自动创建)
│   ├── app.db                         # SQLite数据库
│   ├── chroma\                        # ChromaDB向量库
│   │   ├── literature_chunks\         # 主集合 (文本+表格)
│   │   └── literature_tables\         # 表格专用集合
│   ├── uploads\                       # 上传的原始文件
│   │   └── {user_id}\
│   │       └── *.pdf, *.docx, *.xlsx
│   ├── papers\                        # 论文工作区
│   │   └── {paper_id}\
│   │       ├── original.pdf           # 原始文件副本
│   │       ├── paper_profile.json     # 结构化分析结果
│   │       ├── chunks.json            # 分块结果
│   │       └── paper_notes.md         # 用户笔记
│   └── student_papers\                # 学生论文
│       └── {paper_id}\
│           └── content.md
│
├── agent\                             # Python虚拟环境
│   ├── Scripts\                        # Windows可执行文件
│   └── Lib\                           # 依赖包
│
├── start_backend.bat                  # 启动后端脚本
├── start_figma_ui.bat                 # 启动前端脚本
├── start_webui.bat                    # 启动旧版Gradio (可选)
├── requirements.txt                   # Python依赖
└── README.md                          # 本文件
```

---

## 从零开始部署

### 环境要求

- **操作系统**: Windows 10/11 (优先), Linux/macOS 也可
- **Python**: 3.10+
- **Node.js**: 18+
- **内存**: 8GB+ (推荐16GB，用于模型加载)
- **磁盘**: 10GB+ 可用空间

### 步骤 1: 克隆/准备项目

```powershell
# 进入项目目录
cd D:\agent_litkb

# 如果还没有虚拟环境，创建它
python -m venv agent
```

### 步骤 2: 安装后端依赖

```powershell
# 激活虚拟环境
.\agent\Scripts\activate.bat

# 安装依赖 (requirements.txt 应包含以下包)
pip install fastapi uvicorn sqlalchemy chromadb sentence-transformers
pip install rank_bm25 unstructured pdfplumber python-docx pandas openai
pip install python-multipart python-jose passlib

# 或者如果已有 requirements.txt
pip install -r requirements.txt
```

**关键依赖说明**:

```txt
# requirements.txt 核心依赖
fastapi>=0.115.0
uvicorn[standard]>=0.32.0
sqlalchemy>=2.0.0
chromadb>=0.6.0
sentence-transformers>=3.0.0
rank_bm25>=0.2.0
unstructured>=0.22.0
pdfplumber>=0.11.0
python-docx>=1.1.0
pandas>=2.0.0
openai>=1.0.0
python-multipart>=0.0.17
python-jose[cryptography]>=3.3.0
passlib[bcrypt]>=1.7.4
```

### 步骤 3: 配置阿里云百炼 API

**方式一: 环境变量 (推荐)**

```powershell
# PowerShell (当前会话有效)
$env:DASHSCOPE_API_KEY="你的api key"

# 或者永久设置 (系统环境变量)
[Environment]::SetEnvironmentVariable("DASHSCOPE_API_KEY", "api key", "User")
```

**方式二: 配置文件**

编辑 `backend/config.py`:

```python
LLM_API_KEY = "api key"  # 直接填写 (不推荐用于生产)
```

### 步骤 4: 配置 HuggingFace 镜像 (国内访问)

```powershell
# PowerShell
$env:HF_ENDPOINT="https://hf-mirror.com"

# 或者永久设置
[Environment]::SetEnvironmentVariable("HF_ENDPOINT", "https://hf-mirror.com", "User")
```

### 步骤 5: 启动后端

```powershell
# 确保在虚拟环境中
.\agent\Scripts\activate.bat

# 启动后端 (会自动下载嵌入模型)
.\start_backend.bat

# 或者手动启动
cd backend
uvicorn main:app --host 0.0.0.0 --port 9000 --reload
```

**首次启动会下载**:
- `BAAI/bge-small-zh-v1.5` (约 100MB) - 嵌入模型
- `BAAI/bge-reranker-large` (约 1GB) - 重排序模型

下载完成后，访问 `http://127.0.0.1:9000/` 应看到:
```json
{
  "message": "Local Literature RAG Agent backend is running.",
  "api_prefix": "/api"
}
```

### 步骤 6: 安装前端依赖

```powershell
# 新开一个 PowerShell 窗口
cd D:\agent_litkb\figmaUI

# 安装依赖
npm install

# 关键依赖包括
npm install react-markdown remark-math rehype-katex rehype-highlight
npm install copy-to-clipboard lucide-react
```

### 步骤 7: 启动前端

```powershell
cd D:\agent_litkb\figmaUI

# 开发模式
npm run dev

# 或者使用脚本 (如果配置了)
cd D:\agent_litkb
.\start_figma_ui.bat
```

访问 `http://127.0.0.1:5173`

### 步骤 8: 登录测试

1. 打开 `http://127.0.0.1:5173`
2. 使用默认账号登录:
   - 用户名: `admin`
   - 密码: `admin123`
3. 进入 Research Copilot 页面

---

## RAG 架构详解

### 1. 文档结构化提取

**代码**: `backend/document_processing.py`

```python
# 核心类
@dataclass
class DocumentElement:
    content: str
    type: str = "text"           # "text" | "table" | "heading"
    page_num: Optional[int] = None
    section_title: Optional[str] = None
    element_id: Optional[str] = None

@dataclass 
class TableElement(DocumentElement):
    table_data: List[List[str]]   # 二维数组保留行列
    headers: List[str]
    caption: Optional[str]
```

**提取流程**:
1. PDF → `pdfplumber.open()` → 提取文本 + 表格
2. 表格 → `TableElement` → 保留行列结构
3. 文本 → `DocumentElement` → 按段落切分
4. 元数据 → page_num, section_title, element_id

### 2. 语义分块

**代码**: `document_processing.py::semantic_chunking()`

```python
def semantic_chunking(elements: List[DocumentElement], 
                      max_chunk_size: int = 1000,
                      overlap_size: int = 100) -> List[DocumentElement]:
    # 策略:
    # 1. 表格作为独立块，不分割
    # 2. 文本按段落边界切分
    # 3. 大段落按句子分割
    # 4. 相邻块保留重叠 (100字符)
```

### 3. 双索引架构

**代码**: `backend/rag.py`

```python
# 主集合: 文本 + 表格 (统一检索)
collection = chroma_client.get_or_create_collection(
    name="literature_chunks",
    metadata={"hnsw:space": "cosine"},
)

# 表格专用集合 (可独立检索)
table_collection = chroma_client.get_or_create_collection(
    name="literature_tables",
    metadata={"hnsw:space": "cosine"},
)

# BM25索引 (内存中)
_bm25_index: Optional[BM25Okapi] = None
```

**索引流程**:
1. 文本块 → `collection.add()` → 向量索引
2. 表格块 → `table_collection.add()` + `collection.add()` → 双索引
3. 重建 → `build_bm25_index()` → BM25索引

### 4. 混合检索 + RRF融合

**代码**: `backend/rag.py::hybrid_search()`

```python
def hybrid_search(query: str, where_filter: Optional[Dict], top_k: int = 20):
    # 1. 向量检索 (ChromaDB)
    vector_results = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k * 2,
        where=where_filter,
    )
    
    # 2. BM25检索 (rank_bm25)
    bm25_scores = bm25.get_scores(tokenized_query)
    
    # 3. RRF融合
    # score = 1/(k + rank_vector) + 1/(k + rank_bm25)
    # k=60, 双重来源加分
    
    return final_docs, final_metas, final_scores
```

### 5. Cross-Encoder重排序

**代码**: `backend/rag.py::rerank_results()`

```python
def rerank_results(query: str, documents: List[str], 
                   metadatas: List[Dict], top_k: int = 5):
    reranker = CrossEncoder('BAAI/bge-reranker-large')
    
    # 构建查询-文档对
    pairs = [[query, doc] for doc in documents]
    
    # 打分 (比双塔模型更精确)
    scores = reranker.predict(pairs)
    
    # 取 Top-k
    return top_k_results
```

### 6. 强制引用Prompt

**代码**: `backend/rag.py::SYSTEM_PROMPT`

```python
SYSTEM_PROMPT = """
你是Top高校遥感博士导师，请协助学生完成博士论文。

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
"""
```

### 7. 拒绝回答机制

**代码**: `backend/rag.py::rag_query()`

```python
SIMILARITY_THRESHOLD = 0.3  # 可配置

if not documents or (scores and max(scores) < SIMILARITY_THRESHOLD):
    return {
        "answer": "根据现有文献库无法找到足够相关的信息来回答该问题...",
        "sources": [],
        "insufficient_evidence": True,
        "confidence": max(scores) if scores else 0.0,
    }
```

### 8. 后处理校验

**代码**: `backend/rag.py::_validate_citations()`

```python
def _validate_citations(answer: str, sources: List[Dict]) -> str:
    # 检查引用标记 [Page X], [Sec X.X], [Table Y]
    # 检查数值是否有附近引用
    # 缺失则添加警告
    if not has_citation or has_unsupported_numbers:
        answer += "\n\n⚠️ **引用警告**：此回答可能缺少完整的文献引用标注。"
    return answer
```

---

## 配置说明

### 核心配置项 (`backend/config.py`)

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `EMBEDDING_MODEL_NAME` | `BAAI/bge-small-zh-v1.5` | 嵌入模型 |
| `RERANK_MODEL` | `BAAI/bge-reranker-large` | 重排序模型 |
| `CHUNK_SIZE` | `1000` | 语义分块大小 |
| `CHUNK_OVERLAP` | `100` | 分块重叠大小 |
| `TOP_K` | `5` | 最终返回的chunk数 |
| `RETRIEVAL_THRESHOLD` | `0.3` | 拒绝回答阈值 |
| `BM25_WEIGHT` | `0.5` | RRF融合权重 |
| `USE_RERANKER` | `True` | 是否启用重排序 |
| `LLM_MODEL_NAME` | `qwen3-8b` | LLM模型名 |
| `LLM_API_BASE` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | API地址 |

### 环境变量

| 变量名 | 用途 | 示例 |
|--------|------|------|
| `DASHSCOPE_API_KEY` | 阿里云百炼API Key | `sk-xxx...` |
| `LLM_API_KEY` | 备选API Key | `sk-xxx...` |
| `HF_ENDPOINT` | HuggingFace镜像 | `https://hf-mirror.com` |
| `ZOTERO_DATA_DIR` | Zotero数据目录 | `C:/Users/Admin/Zotero` |

---

## 验证测试

### 测试 1: 表格提取

1. 上传含表格的PDF (如 SatMAE.pdf)
2. 检查 `data/papers/{id}/chunks.json`
3. 验证表格是否保留行列结构

### 测试 2: 混合检索

1. 提问: "Table 1 中 SatMAE 的准确率是多少?"
2. 检查后端日志: 应看到 `hybrid_search` 调用
3. 验证返回结果包含表格内容

### 测试 3: 强制引用

1. 提问: "SatMAE 在 fMoW 上的表现如何?"
2. 检查回答: 应包含 `[Table X]` 或 `[Sec X.X]` 标记
3. 检查数值: 应与原文一致，非估算值

### 测试 4: 拒绝回答

1. 提问: "量子计算在遥感中的应用?" (假设文献库无相关内容)
2. 检查回答: 应返回 "根据现有文献库无法找到足够相关的信息..."

### 测试 5: 流式输出

1. 提问任意问题
2. 观察前端: 回答应逐字出现 (打字机效果)
3. 测试打断: 在生成过程中发送新问题

---

## 常见问题

### Q1: 模型下载失败 / HuggingFace连接超时

**解决**:
```powershell
$env:HF_ENDPOINT="https://hf-mirror.com"
# 或禁用重排序
# backend/config.py: USE_RERANKER = False
```

### Q2: 上传PDF报错 "TableElement.__init__() missing 1 required positional argument"

**解决**: 确保 `document_processing.py` 中 `DocumentElement` 的字段顺序正确:
```python
@dataclass
class DocumentElement:
    content: str                    # 无默认值，必须在最前
    type: str = "text"              # 有默认值，在后
    ...
```

### Q3: ChromaDB报错 "Expected metadata value to be a str, int, float or bool, got []"

**解决**: 确保所有元数据值都是基本类型，列表需转为字符串:
```python
metadata["table_headers"] = ", ".join(headers)  # 非列表
```

### Q4: 阿里云百炼API报错 "enable_thinking must be set to false"

**解决**: 已在 `rag.py::call_llm_stream()` 中设置:
```python
extra_body={"enable_thinking": False}
```

### Q5: 如何禁用重排序以加快响应?\n
**解决**: 修改 `backend/config.py`:
```python
USE_RERANKER = False
```

---

## 开发路线图

### 第一阶段 (已完成)
- ✅ 语义分块 + 表格保护
- ✅ 双索引架构 (文本+表格)
- ✅ 混合检索 (向量+BM25)
- ✅ RRF融合
- ✅ Cross-Encoder重排序
- ✅ 强制引用Prompt
- ✅ 拒绝回答机制
- ✅ 流式输出

### 第二阶段 (待实现)
- ⬜ LLM-based Query Rewriting (查询分解)
- ⬜ 知识图谱 (Neo4j + 实体关系抽取)
- ⬜ 表格专用检索增强 (查询意图识别)
- ⬜ 图片/图表理解 (DePlot/Table Transformer)
- ⬜ 引用锚点交互 (前端跳转原文)

---

## 参考文档

- [阿里云百炼文档](https://help.aliyun.com/document_detail/2587491.html)
- [ChromaDB文档](https://docs.trychroma.com/)
- [SentenceTransformers文档](https://www.sbert.net/)
- [FastAPI文档](https://fastapi.tiangolo.com/)

---

**最后更新**: 2026-04-04
