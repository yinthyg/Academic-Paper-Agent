import { useState, useEffect } from "react";
import { Check, Save, Download } from "lucide-react";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { useAuth } from "../lib/auth-context";
import * as api from "../lib/api";
import { Editor } from "../../components/editor/Editor";
import type { JSONContent } from "@tiptap/react";

interface PaperEditorNewProps {
  paperId: number | null;
}

export function PaperEditorNew({ paperId }: PaperEditorNewProps) {
  const { token } = useAuth();
  const [paper, setPaper] = useState<api.StudentPaper | null>(null);
  const [editorContent, setEditorContent] = useState<JSONContent>({ type: "doc", content: [{ type: "paragraph" }] });
  const [isSaving, setIsSaving] = useState(false);
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [isExporting, setIsExporting] = useState<null | "docx" | "pdf">(null);

  useEffect(() => {
    if (paperId && token) {
      loadPaper();
    } else {
      setPaper(null);
      setEditorContent({ type: "doc", content: [{ type: "paragraph" }] });
    }
  }, [paperId, token]);

  const loadPaper = async () => {
    if (!token || !paperId) return;
    try {
      const data = await api.getStudentPaper(token, paperId);
      setPaper(data);
      // Load Tiptap JSON content (fallback handled by backend)
      const ws = await api.workspaceLoad(token, paperId);
      setEditorContent(ws.content || { type: "doc", content: [{ type: "paragraph" }] });
    } catch (error) {
      console.error("Failed to load paper:", error);
    }
  };

  const countWords = (json: any) => {
    // naive word count: flatten text nodes
    const texts: string[] = [];
    const walk = (node: any) => {
      if (!node) return;
      if (typeof node.text === "string") texts.push(node.text);
      if (Array.isArray(node.content)) node.content.forEach(walk);
    };
    walk(json);
    return texts.join(" ").trim().split(/\s+/).filter(Boolean).length;
  };

  if (!paperId) {
    return (
      <div className="flex-1 flex items-center justify-center bg-white">
        <div className="text-center">
          <h2 className="text-xl font-semibold text-gray-900 mb-2">
            Welcome to Paper Workspace
          </h2>
          <p className="text-gray-500">Select a paper or create a new one to start writing</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 flex flex-col bg-white">
      {/* Header */}
      <div className="border-b border-gray-200 p-4">
        <div className="flex items-center justify-between mb-2">
          <h2 className="text-lg font-semibold text-gray-900">
            {paper?.title || "Loading..."}
          </h2>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                className="gap-2"
                disabled={!token || !paperId || isExporting != null}
                onClick={async () => {
                  if (!token || !paperId) return;
                  setIsExporting("docx");
                  try {
                    const blob = await api.workspaceExport(token, paperId, "docx");
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `paper_${paperId}.docx`;
                    a.click();
                    URL.revokeObjectURL(url);
                  } catch (e) {
                    alert(e instanceof Error ? e.message : "导出失败");
                  } finally {
                    setIsExporting(null);
                  }
                }}
              >
                <Download className="size-4" />
                {isExporting === "docx" ? "导出中..." : "导出 Word"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                className="gap-2"
                disabled={!token || !paperId || isExporting != null}
                onClick={async () => {
                  if (!token || !paperId) return;
                  setIsExporting("pdf");
                  try {
                    const blob = await api.workspaceExport(token, paperId, "pdf");
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `paper_${paperId}.pdf`;
                    a.click();
                    URL.revokeObjectURL(url);
                  } catch (e) {
                    alert(e instanceof Error ? e.message : "导出失败");
                  } finally {
                    setIsExporting(null);
                  }
                }}
              >
                <Download className="size-4" />
                {isExporting === "pdf" ? "导出中..." : "导出 PDF"}
              </Button>
            </div>
            <Badge variant="outline" className="text-xs">
              {countWords(editorContent)} words
            </Badge>
            <div className="flex items-center gap-2 text-xs">
              {isSaving ? (
                <span className="text-gray-500 flex items-center gap-1">
                  <Save className="size-3 animate-pulse" />
                  Saving...
                </span>
              ) : saveError ? (
                <span className="text-red-600 flex items-center gap-1">
                  Error: {saveError}
                </span>
              ) : lastSaved ? (
                <span className="text-green-600 flex items-center gap-1">
                  <Check className="size-3" />
                  Saved {lastSaved.toLocaleTimeString()}
                </span>
              ) : (
                <span className="text-gray-500">Ready</span>
              )}
            </div>
          </div>
        </div>
        <p className="text-sm text-gray-500">
          Write your paper with AI-assisted citations and feedback
        </p>
      </div>

      {/* Editor */}
      <div className="flex-1 overflow-auto">
        <div className="max-w-4xl mx-auto p-8">
          <Editor
            initialContent={editorContent}
            disabled={!token || !paperId}
            onSave={async (json) => {
              if (!token || !paperId) return;
              setIsSaving(true);
              setSaveError(null);
              try {
                await api.workspaceSave(token, paperId, json);
                setLastSaved(new Date());
              } catch (e) {
                setSaveError(e instanceof Error ? e.message : "Save failed");
              } finally {
                setIsSaving(false);
              }
            }}
            onSearchCitations={async (q) => {
              if (!token) return [];
              return await api.zoteroSearch(token, q, 20);
            }}
            onUploadImage={async (file) => {
              if (!token) throw new Error("Not authenticated");
              const res = await api.workspaceUploadImage(token, file);
              return api.workspaceImageUrl(res.url, token);
            }}
            placeholder="Start writing your paper here…"
          />
        </div>
      </div>

      {/* (Phase 1) keep footer simple; section navigation will be re-designed for rich-text later */}
    </div>
  );
}
