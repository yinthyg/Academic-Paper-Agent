import { useState, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import rehypeHighlight from "rehype-highlight";
import { Copy, Check } from "lucide-react";
import copy from "copy-to-clipboard";
import "katex/dist/katex.min.css";
import "highlight.js/styles/github.css";

interface MarkdownMessageProps {
  content: string;
  className?: string;
  enableCitationLinks?: boolean;
  onCitationClick?: (citation: string) => void;
}

// 代码块组件，带复制按钮
function CodeBlock({
  inline,
  className,
  children,
  ...props
}: {
  inline?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = useCallback(() => {
    const code = String(children).replace(/\n$/, "");
    copy(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }, [children]);

  const match = /language-(\w+)/.exec(className || "");
  const language = match ? match[1] : "";

  if (inline) {
    return (
      <code
        className="bg-gray-200 px-1.5 py-0.5 rounded text-sm font-mono text-gray-800"
        {...props}
      >
        {children}
      </code>
    );
  }

  return (
    <div className="relative group my-4">
      <div className="flex items-center justify-between bg-gray-800 text-gray-200 px-4 py-2 rounded-t-lg text-xs">
        <span className="font-mono">{language || "code"}</span>
        <button
          onClick={handleCopy}
          className="flex items-center gap-1.5 text-gray-400 hover:text-white transition-colors"
        >
          {copied ? (
            <>
              <Check className="w-4 h-4" />
              <span>已复制</span>
            </>
          ) : (
            <>
              <Copy className="w-4 h-4" />
              <span>复制</span>
            </>
          )}
        </button>
      </div>
      <pre className="bg-gray-50 p-4 rounded-b-lg overflow-x-auto border border-gray-200">
        <code className={className} {...props}>
          {children}
        </code>
      </pre>
    </div>
  );
}

// 引用高亮组件
function CitationSpan({ 
  children, 
  onClick 
}: { 
  children: React.ReactNode; 
  onClick?: () => void;
}) {
  return (
    <span 
      className="bg-blue-100 text-blue-800 px-1.5 py-0.5 rounded text-xs font-medium cursor-pointer hover:bg-blue-200 transition-colors"
      onClick={onClick}
      title="点击查看引用来源"
    >
      {children}
    </span>
  );
}

// 处理引用高亮的插件
function processCitations(content: string): string {
  // 匹配引用格式：[Page X], [Sec X.X], [Table Y], [Fig X], [Doc X]
  return content.replace(
    /\[(Page|Sec|Table|Fig|Figure|Doc)\s+([^\]]+)\]/gi,
    '<cite class="citation">[$1 $2]</cite>'
  );
}

export function MarkdownMessage({ 
  content, 
  className = "",
  enableCitationLinks = false,
  onCitationClick,
}: MarkdownMessageProps) {
  // 处理引用高亮（简单文本替换方式）
  const processedContent = enableCitationLinks 
    ? content.replace(
        /(\[(Page|Sec|Table|Fig|Figure|Doc)\s+([^\]]+)\])/gi,
        '**$1**'
      )
    : content;

  return (
    <div className={`prose prose-sm max-w-none ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeHighlight]}
        components={{
          code: CodeBlock,
          strong: ({ children }) => {
            const text = String(children);
            // 检测是否为引用格式
            if (enableCitationLinks && /^\[(Page|Sec|Table|Fig|Figure|Doc)\s+.+\]$/i.test(text)) {
              return (
                <CitationSpan onClick={() => onCitationClick?.(text)}>
                  {children}
                </CitationSpan>
              );
            }
            return <strong className="font-bold text-gray-900">{children}</strong>;
          },
          table: ({ children }) => (
            <div className="overflow-x-auto my-4">
              <table className="min-w-full border-collapse border border-gray-300">
                {children}
              </table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-gray-100">{children}</thead>
          ),
          th: ({ children }) => (
            <th className="border border-gray-300 px-4 py-2 text-left font-semibold text-gray-700">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="border border-gray-300 px-4 py-2 text-gray-600">
              {children}
            </td>
          ),
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-blue-500 pl-4 py-2 my-4 bg-blue-50 text-gray-700 italic">
              {children}
            </blockquote>
          ),
          ul: ({ children }) => (
            <ul className="list-disc pl-6 my-2 space-y-1">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="list-decimal pl-6 my-2 space-y-1">{children}</ol>
          ),
          h1: ({ children }) => (
            <h1 className="text-2xl font-bold text-gray-900 mt-6 mb-4">{children}</h1>
          ),
          h2: ({ children }) => (
            <h2 className="text-xl font-bold text-gray-900 mt-5 mb-3">{children}</h2>
          ),
          h3: ({ children }) => (
            <h3 className="text-lg font-bold text-gray-900 mt-4 mb-2">{children}</h3>
          ),
          p: ({ children }) => <p className="my-2 leading-relaxed">{children}</p>,
          a: ({ href, children }) => (
            <a
              href={href}
              className="text-blue-600 hover:text-blue-800 underline"
              target="_blank"
              rel="noopener noreferrer"
            >
              {children}
            </a>
          ),
          em: ({ children }) => (
            <em className="italic text-gray-700">{children}</em>
          ),
          hr: () => <hr className="my-6 border-gray-300" />,
        }}
      >
        {processedContent}
      </ReactMarkdown>
    </div>
  );
}

// 流式消息组件（处理不完整的 Markdown）
export function StreamingMessage({ 
  content, 
  className = "",
  enableCitationLinks = false,
  onCitationClick,
}: MarkdownMessageProps) {
  // 处理不完整的 Markdown
  const processedContent = content
    .replace(/```(\w*)\n([^`]*)$/, (match, lang, code) => {
      if (!code.includes("```")) {
        return match;
      }
      return match;
    })
    .replace(/`([^`]*)$/, "`$1`")
    .replace(/\*\*([^*]*)$/, "**$1**")
    .replace(/\*([^*]*)$/, "*$1*");

  // 处理引用高亮
  const finalContent = enableCitationLinks 
    ? processedContent.replace(
        /(\[(Page|Sec|Table|Fig|Figure|Doc)\s+([^\]]+)\])/gi,
        '**$1**'
      )
    : processedContent;

  return (
    <div className={`prose prose-sm max-w-none ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[rehypeKatex, rehypeHighlight]}
        components={{
          code: ({ inline, className, children, ...props }) => {
            if (inline) {
              return (
                <code
                  className="bg-gray-200 px-1.5 py-0.5 rounded text-sm font-mono text-gray-800"
                  {...props}
                >
                  {children}
                </code>
              );
            }
            return (
              <pre className="bg-gray-50 p-4 rounded-lg overflow-x-auto border border-gray-200 my-4">
                <code className={className} {...props}>
                  {children}
                </code>
              </pre>
            );
          },
          strong: ({ children }) => {
            const text = String(children);
            if (enableCitationLinks && /^\[(Page|Sec|Table|Fig|Figure|Doc)\s+.+\]$/i.test(text)) {
              return (
                <CitationSpan onClick={() => onCitationClick?.(text)}>
                  {children}
                </CitationSpan>
              );
            }
            return <strong className="font-bold text-gray-900">{children}</strong>;
          },
          table: ({ children }) => (
            <div className="overflow-x-auto my-4">
              <table className="min-w-full border-collapse border border-gray-300">
                {children}
              </table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-gray-100">{children}</thead>
          ),
          th: ({ children }) => (
            <th className="border border-gray-300 px-4 py-2 text-left font-semibold text-gray-700">
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td className="border border-gray-300 px-4 py-2 text-gray-600">
              {children}
            </td>
          ),
          blockquote: ({ children }) => (
            <blockquote className="border-l-4 border-blue-500 pl-4 py-2 my-4 bg-blue-50 text-gray-700 italic">
              {children}
            </blockquote>
          ),
          ul: ({ children }) => (
            <ul className="list-disc pl-6 my-2 space-y-1">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="list-decimal pl-6 my-2 space-y-1">{children}</ol>
          ),
          h1: ({ children }) => (
            <h1 className="text-2xl font-bold text-gray-900 mt-6 mb-4">{children}</h1>
          ),
          h2: ({ children }) => (
            <h2 className="text-xl font-bold text-gray-900 mt-5 mb-3">{children}</h2>
          ),
          h3: ({ children }) => (
            <h3 className="text-lg font-bold text-gray-900 mt-4 mb-2">{children}</h3>
          ),
          p: ({ children }) => <p className="my-2 leading-relaxed">{children}</p>,
          a: ({ href, children }) => (
            <a
              href={href}
              className="text-blue-600 hover:text-blue-800 underline"
              target="_blank"
              rel="noopener noreferrer"
            >
              {children}
            </a>
          ),
          em: ({ children }) => (
            <em className="italic text-gray-700">{children}</em>
          ),
          hr: () => <hr className="my-6 border-gray-300" />,
        }}
      >
        {finalContent}
      </ReactMarkdown>
      {/* 光标效果 */}
      <span className="inline-block w-2 h-5 bg-gray-900 ml-1 animate-pulse" />
    </div>
  );
}
