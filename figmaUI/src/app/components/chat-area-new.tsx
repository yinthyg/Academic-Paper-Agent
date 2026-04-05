import { useState, useRef, useEffect, useCallback } from "react";
import { Send, Loader2, ChevronDown } from "lucide-react";
import { Button } from "./ui/button";
import { Textarea } from "./ui/textarea";
import { Badge } from "./ui/badge";
import { useAuth } from "../lib/auth-context";
import * as api from "../lib/api";
import { MarkdownMessage, StreamingMessage } from "./markdown-message";

interface ChatAreaNewProps {
  conversationId: number | null;
}

// 检测是否接近底部的阈值（像素）
const SCROLL_THRESHOLD = 100;

export function ChatAreaNew({ conversationId }: ChatAreaNewProps) {
  const { token } = useAuth();
  const [messages, setMessages] = useState<api.Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [streamingContent, setStreamingContent] = useState("");
  const [isThinking, setIsThinking] = useState(false);
  const [source, setSource] = useState<"all" | "zotero" | "upload">("all");
  
  // 智能滚动相关状态
  const [showScrollButton, setShowScrollButton] = useState(false);
  const [isAutoScrollEnabled, setIsAutoScrollEnabled] = useState(true);
  
  const scrollRef = useRef<HTMLDivElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const isUserScrollingRef = useRef(false);
  const scrollTimeoutRef = useRef<number | null>(null);

  // 加载消息
  useEffect(() => {
    if (conversationId && token) {
      loadMessages();
    } else {
      setMessages([]);
    }
  }, [conversationId, token]);

  // 智能滚动逻辑
  const scrollToBottom = useCallback((behavior: ScrollBehavior = "smooth") => {
    if (messagesEndRef.current && isAutoScrollEnabled) {
      messagesEndRef.current.scrollIntoView({ behavior, block: "end" });
    }
  }, [isAutoScrollEnabled]);

  // 检查是否在底部
  const checkIfNearBottom = useCallback(() => {
    if (!scrollRef.current) return true;
    const { scrollTop, scrollHeight, clientHeight } = scrollRef.current;
    return scrollHeight - scrollTop - clientHeight < SCROLL_THRESHOLD;
  }, []);

  // 处理滚动事件
  const handleScroll = useCallback(() => {
    if (!scrollRef.current) return;
    
    const isNearBottom = checkIfNearBottom();
    
    // 如果用户手动滚动到上方，禁用自动滚动
    if (!isNearBottom && isAutoScrollEnabled) {
      setIsAutoScrollEnabled(false);
      setShowScrollButton(true);
    }
    
    // 如果用户滚动到底部，重新启用自动滚动
    if (isNearBottom && !isAutoScrollEnabled) {
      setIsAutoScrollEnabled(true);
      setShowScrollButton(false);
    }
  }, [checkIfNearBottom, isAutoScrollEnabled]);

  // 监听消息变化和流式内容变化，自动滚动
  useEffect(() => {
    if (isAutoScrollEnabled) {
      scrollToBottom(streamingContent ? "auto" : "smooth");
    }
  }, [messages, streamingContent, isAutoScrollEnabled, scrollToBottom]);

  // 用户发送消息后，强制滚动到底部
  useEffect(() => {
    if (messages.length > 0 && messages[messages.length - 1].role === "user") {
      setIsAutoScrollEnabled(true);
      setShowScrollButton(false);
      scrollToBottom("smooth");
    }
  }, [messages, scrollToBottom]);

  const loadMessages = async () => {
    if (!token || !conversationId) return;

    try {
      const data = await api.getConversationMessages(token, conversationId);
      setMessages(data);
      // 加载消息后滚动到底部
      setTimeout(() => scrollToBottom("auto"), 100);
    } catch (error) {
      console.error("Failed to load messages:", error);
    }
  };

  const handleSend = async () => {
    if (!input.trim() || isLoading || !token || !conversationId) return;

    const userInput = input;
    setInput("");
    setIsLoading(true);
    setStreamingContent("");
    setIsThinking(true);
    
    // 用户发送消息时，启用自动滚动
    setIsAutoScrollEnabled(true);
    setShowScrollButton(false);

    try {
      // Create user message
      await api.createMessage(token, conversationId, {
        role: "user",
        content: userInput,
      });

      // 重新加载消息以显示用户消息
      await loadMessages();

      // Stream assistant response (真正流式，实时显示)
      await api.chatStream(
        token,
        conversationId,
        (chunk) => {
          // 第一块数据到达时，停止"思考中"状态
          setIsThinking(false);
          // 直接追加到显示内容，实现真正的实时流式效果
          setStreamingContent((prev) => prev + chunk);
        },
        () => {
          // On stream end, reload all messages
          setStreamingContent("");
          setIsThinking(false);
          loadMessages();
          setIsLoading(false);
        },
        (error) => {
          // On error
          console.error("Stream error:", error);
          setStreamingContent((prev) => prev + "\n\n[错误：连接中断]");
          setIsThinking(false);
          setIsLoading(false);
        },
        { source }
      );
    } catch (error) {
      console.error("Failed to send message:", error);
      setIsLoading(false);
      setStreamingContent("");
      setIsThinking(false);
    }
  };

  // 点击"新消息"按钮，滚动到底部
  const handleScrollToBottom = () => {
    setIsAutoScrollEnabled(true);
    setShowScrollButton(false);
    scrollToBottom("smooth");
  };

  // 处理引用点击
  const handleCitationClick = (citation: string) => {
    console.log("Citation clicked:", citation);
    // TODO: 实现跳转到右侧论文浏览器的对应位置
    // 可以触发一个全局事件或调用父组件传递的回调函数
  };

  if (!conversationId) {
    return (
      <div className="flex-1 flex items-center justify-center bg-white">
        <div className="text-center">
          <h2 className="text-xl font-semibold text-gray-900 mb-2">
            Welcome to Research Copilot
          </h2>
          <p className="text-gray-500">
            Select a conversation or create a new one to get started
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col min-h-0 bg-white relative">
      {/* Header - 固定高度 */}
      <div className="border-b border-gray-200 p-4 bg-white flex-shrink-0">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold text-gray-900">Research Chat</h2>
            <p className="text-sm text-gray-500">Ask questions about research papers</p>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-gray-500">来源</span>
            <select
              className="h-8 rounded-md border bg-white px-2 text-xs text-gray-900"
              value={source}
              onChange={(e) => setSource(e.target.value as any)}
              disabled={isLoading}
            >
              <option value="all">全部</option>
              <option value="zotero">Zotero</option>
              <option value="upload">上传</option>
            </select>
          </div>
        </div>
      </div>

      {/* Messages - 可滚动区域，固定高度 */}
      <div 
        className="flex-1 min-h-0 overflow-y-auto p-6 relative"
        ref={scrollRef}
        onScroll={handleScroll}
      >
        <div className="max-w-4xl mx-auto space-y-6">
          {messages.map((message) => (
            <div
              key={message.id}
              className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[80%] ${
                  message.role === "user"
                    ? "bg-blue-600 text-white rounded-2xl rounded-tr-sm px-4 py-3"
                    : "space-y-3"
                }`}
              >
                {message.role === "user" ? (
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">
                    {message.content}
                  </p>
                ) : (
                  <>
                    {/* Tool Source Badge + Warnings */}
                    <div className="flex items-center gap-2 mb-2 flex-wrap">
                      <Badge variant="outline" className="text-xs">
                        RAG Search
                      </Badge>
                      
                      {/* 低可信警告 */}
                      {(message as any).insufficient_evidence && (
                        <Badge variant="outline" className="text-xs bg-yellow-100 text-yellow-800 border-yellow-300">
                          ⚠️ 证据不足
                        </Badge>
                      )}
                      
                      {/* 引用警告 */}
                      {message.content?.includes("引用警告") && (
                        <Badge variant="outline" className="text-xs bg-orange-100 text-orange-800 border-orange-300">
                          ⚠️ 引用缺失
                        </Badge>
                      )}
                    </div>

                    {/* Assistant Message Content - Markdown 渲染 */}
                    <div className="bg-gray-100 rounded-2xl rounded-tl-sm px-4 py-3">
                      <MarkdownMessage 
                        content={message.content}
                        className="text-sm text-gray-900"
                        enableCitationLinks={true}
                        onCitationClick={handleCitationClick}
                      />
                    </div>

                    {/* Sources/Citations - 丰富的引用信息 */}
                    {message.sources && message.sources.length > 0 && (
                      <div className="bg-blue-50 border border-blue-200 rounded-lg p-3">
                        <h4 className="text-xs font-semibold text-blue-900 mb-2">
                          References
                        </h4>
                        <div className="space-y-2">
                          {message.sources.map((source, idx) => (
                            <div
                              key={idx}
                              className="text-xs text-blue-900 flex items-start gap-2 hover:bg-blue-100 p-1 rounded cursor-pointer transition-colors"
                              onClick={() => {
                                if (source.document_id) {
                                  console.log("Navigate to document:", source.document_id, "page:", (source as any).page_num);
                                }
                              }}
                            >
                              <span className="font-mono font-medium shrink-0">
                                [{(source as any).is_table ? "Table" : "Doc"} {source.document_id}]
                              </span>
                              <div className="flex-1 min-w-0">
                                <p className="font-medium truncate">{source.original_name}</p>
                                <div className="flex items-center gap-2 text-blue-700 mt-0.5">
                                  {(source as any).page_num && (
                                    <span>Page {(source as any).page_num}</span>
                                  )}
                                  {(source as any).section_title && (
                                    <span className="truncate">· {(source as any).section_title}</span>
                                  )}
                                  {(source as any).table_caption && (
                                    <span className="truncate">· {(source as any).table_caption}</span>
                                  )}
                                  {(source as any).relevance_score !== undefined && (
                                    <span className="text-gray-500">
                                      · 相关度: {((source as any).relevance_score * 100).toFixed(0)}%
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                    
                    {/* 无来源警告 */}
                    {(!message.sources || message.sources.length === 0) && !message.content?.includes("根据现有文献无法确认") && (
                      <div className="bg-yellow-50 border border-yellow-200 rounded-lg p-3 mt-2">
                        <p className="text-xs text-yellow-800">
                          ⚠️ 此回答未引用具体文献来源，建议人工核实。
                        </p>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          ))}

          {/* Streaming Message - 流式输出 */}
          {isLoading && streamingContent && (
            <div className="flex justify-start">
              <div className="max-w-[80%] space-y-3">
                <div className="flex items-center gap-2 mb-2">
                  <Badge variant="outline" className="text-xs">
                    RAG Search
                  </Badge>
                </div>
                <div className="bg-gray-100 rounded-2xl rounded-tl-sm px-4 py-3">
                  <StreamingMessage 
                    content={streamingContent}
                    className="text-sm text-gray-900"
                    enableCitationLinks={true}
                    onCitationClick={handleCitationClick}
                  />
                </div>
              </div>
            </div>
          )}

          {/* Loading Indicator */}
          {isLoading && !streamingContent && (
            <div className="flex justify-start">
              <div className="bg-gray-100 rounded-2xl rounded-tl-sm px-4 py-3 flex items-center gap-2">
                <Loader2 className="size-4 animate-spin text-gray-500" />
                <span className="text-sm text-gray-700">{isThinking ? "模型正在思考..." : "准备输出..."}</span>
              </div>
            </div>
          )}
          
          {/* 用于自动滚动的锚点 */}
          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* 新消息按钮 - 当用户滚动到上方时显示 */}
      {showScrollButton && (
        <button
          onClick={handleScrollToBottom}
          className="absolute bottom-24 left-1/2 transform -translate-x-1/2 
                     bg-white border border-gray-200 shadow-lg rounded-full 
                     px-4 py-2 flex items-center gap-2 text-sm text-gray-700
                     hover:bg-gray-50 transition-all z-10"
        >
          <ChevronDown className="w-4 h-4" />
          <span>新消息</span>
        </button>
      )}

      {/* Input Area - 固定在底部，流式输出时也可输入 */}
      <div className="border-t border-gray-200 p-4 bg-white flex-shrink-0">
        <div className="max-w-4xl mx-auto flex gap-3">
          <Textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSend();
              }
            }}
            placeholder={isLoading ? "AI 正在回答，您可以输入新问题..." : "Ask a research question..."}
            className="flex-1 min-h-[60px] max-h-[200px] resize-none"
          />
          <Button
            onClick={handleSend}
            disabled={!input.trim()}
            size="lg"
            className="px-6"
          >
            <Send className="size-4" />
          </Button>
        </div>
        <p className="text-xs text-gray-400 text-center mt-2">
          {isLoading 
            ? "AI 正在生成回答... 您可以继续输入并发送新问题来打断" 
            : "Press Enter to send, Shift+Enter for new line"}
        </p>
      </div>
    </div>
  );
}
