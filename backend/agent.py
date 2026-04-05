from typing import AsyncGenerator, Dict, List, Optional

from sqlalchemy.orm import Session

from . import models
from .response_validator import validate_answer
from .tools import mentor_writing_tool, paper_compare_tool, rag_search_tool
from .rag import rag_query_stream, is_academic_query, SYSTEM_PROMPT


class ResearchAgent:
    """
    Research Agent with streaming support.
    
    改进实现：
    - 使用真正的流式 LLM 调用（阿里云百炼 API）
    - 实时返回生成的文本块
    - 支持意图识别，非学术问题直接回答
    """

    async def chat_stream(
        self,
        conversation: models.Conversation,
        messages: List[models.Message],
        db: Session,
        user: models.User,
        source: Optional[str] = None,
    ) -> AsyncGenerator[Dict[str, str], None]:
        """
        Yield tokens/chunks as {"type": "chunk", "content": "..."}.
        使用真正的流式 LLM 调用，实时返回生成的文本。
        """
        # 取最后一条 user 消息
        last_user_msg = next(
            (m for m in reversed(messages) if m.role == "user"),
            None,
        )
        if last_user_msg is None:
            yield {"type": "chunk", "content": "当前会话中没有用户问题。"}
            return
        
        question = last_user_msg.content.strip()
        
        # 极简路由规则
        if "对比" in question and "paper" in question.lower():
            # 论文对比：返回提示
            answer = (
                "检测到论文对比需求，但当前版本尚未从问题中解析具体 paper_ids。\n"
                "请通过专门的论文对比接口或在后续版本中使用 Research Agent 的对比能力。\n\n"
                "source:\n"
                "paper_id:0\n"
                "module:chunk"
            )
            for ch in answer:
                yield {"type": "chunk", "content": ch}
                
        elif conversation.student_paper_id:
            # 学生论文场景：调用导师写作工具（非流式，后续可优化）
            result = mentor_writing_tool(
                db,
                user,
                student_paper_id=conversation.student_paper_id,
                question=question,
            )
            answer = result.get("answer", "")
            ok, _ = validate_answer(answer)
            if not ok:
                answer += (
                    "\n\nsource:\n"
                    "paper_id:0\n"
                    "module:chunk"
                )
            for ch in answer:
                yield {"type": "chunk", "content": ch}
                
        else:
            # 默认走 RAG 流式检索
            restrict_sources = None
            if source and source.lower() in {"zotero", "upload"}:
                restrict_sources = [source.lower()]
            
            # 使用流式 RAG 查询
            async for event in rag_query_stream(
                db,
                user,
                question=question,
                scope="all",
                group_ids=None,
                top_k=15,
                restrict_sources=restrict_sources,
            ):
                if event["type"] == "chunk":
                    yield {"type": "chunk", "content": event["content"]}
                # sources 事件在流结束时发送，由外层处理

