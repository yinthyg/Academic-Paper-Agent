import { useEffect, useMemo, useRef, useState } from "react";
import { useEditor, EditorContent, JSONContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Image from "@tiptap/extension-image";
import Placeholder from "@tiptap/extension-placeholder";
import Table from "@tiptap/extension-table";
import TableRow from "@tiptap/extension-table-row";
import TableCell from "@tiptap/extension-table-cell";
import TableHeader from "@tiptap/extension-table-header";
import { Bold, Italic, List, ListOrdered, Heading2, ImageIcon, Table2, Quote, Search } from "lucide-react";
import { Button } from "../../app/components/ui/button";
import { cn } from "../../app/components/ui/utils";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "../../app/components/ui/dialog";
import { Input } from "../../app/components/ui/input";
import { ScrollArea } from "../../app/components/ui/scroll-area";
import { CitationExtension } from "./CitationExtension";

export type EditorSaveFn = (content: JSONContent) => Promise<void> | void;
export type EditorUploadImageFn = (file: File) => Promise<string>;
export type EditorSearchCitationsFn = (q: string) => Promise<
  { id: number; title: string; authors?: string | null; abstract?: string | null; year?: number | null }[]
>;

type Props = {
  initialContent: JSONContent;
  onSave: EditorSaveFn;
  onUploadImage: EditorUploadImageFn;
  onSearchCitations?: EditorSearchCitationsFn;
  placeholder?: string;
  disabled?: boolean;
};

export function Editor({ initialContent, onSave, onUploadImage, onSearchCitations, placeholder, disabled }: Props) {
  const [isDirty, setIsDirty] = useState(false);
  const saveTimerRef = useRef<number | null>(null);
  const lastSavedJsonRef = useRef<string>("");
  const [citeOpen, setCiteOpen] = useState(false);
  const [citeQuery, setCiteQuery] = useState("");
  const [citeLoading, setCiteLoading] = useState(false);
  const [citeItems, setCiteItems] = useState<
    { id: number; title: string; authors?: string | null; abstract?: string | null; year?: number | null }[]
  >([]);

  const extensions = useMemo(
    () => [
      StarterKit,
      Placeholder.configure({
        placeholder: placeholder || "开始写作…（支持标题/列表/表格/图片）",
      }),
      Image.configure({
        inline: false,
        allowBase64: false,
      }),
      CitationExtension,
      Table.configure({
        resizable: true,
      }),
      TableRow,
      TableHeader,
      TableCell,
    ],
    [placeholder]
  );

  const editor = useEditor({
    extensions,
    content: initialContent,
    editable: !disabled,
    onUpdate: ({ editor }) => {
      setIsDirty(true);

      // Detect "/cite" right before cursor to open citation picker.
      // If matched, remove it immediately to avoid polluting the document.
      if (onSearchCitations) {
        const { from } = editor.state.selection;
        const prev = editor.state.doc.textBetween(Math.max(0, from - 5), from, "\n", "\n");
        if (prev === "/cite") {
          editor.chain().focus().deleteRange({ from: from - 5, to: from }).run();
          setCiteOpen(true);
          setCiteQuery("");
          setCiteItems([]);
        }
      }

      // debounce save
      if (saveTimerRef.current != null) window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = window.setTimeout(async () => {
        const json = editor.getJSON();
        const jsonStr = JSON.stringify(json);
        if (jsonStr === lastSavedJsonRef.current) return;
        await onSave(json);
        lastSavedJsonRef.current = jsonStr;
        setIsDirty(false);
      }, 1200);
    },
  });

  // initialize lastSaved snapshot on mount/content change
  useEffect(() => {
    const s = JSON.stringify(initialContent || {});
    lastSavedJsonRef.current = s;
    setIsDirty(false);
  }, [initialContent]);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current != null) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  async function onPickImage() {
    if (!editor) return;
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.onchange = async () => {
      const file = input.files?.[0];
      if (!file) return;
      const url = await onUploadImage(file);
      editor.chain().focus().setImage({ src: url }).run();
    };
    input.click();
  }

  async function openCite() {
    if (!onSearchCitations) return;
    setCiteOpen(true);
    setCiteQuery("");
    setCiteItems([]);
  }

  async function runCiteSearch(q: string) {
    if (!onSearchCitations) return;
    const query = q.trim();
    setCiteQuery(q);
    if (!query) {
      setCiteItems([]);
      return;
    }
    setCiteLoading(true);
    try {
      const items = await onSearchCitations(query);
      setCiteItems(items || []);
    } finally {
      setCiteLoading(false);
    }
  }

  if (!editor) {
    return <div className="rounded-lg border bg-white p-4 text-sm text-gray-600">编辑器加载中...</div>;
  }

  const btnCls = (active: boolean) =>
    cn(
      "h-8 px-2 text-xs",
      active ? "bg-gray-900 text-white hover:bg-gray-800" : "bg-white text-gray-700 hover:bg-gray-50"
    );

  return (
    <div className="rounded-xl border bg-white">
      <div className="flex flex-wrap items-center gap-1 border-b bg-gray-50 p-2">
        <Button
          type="button"
          variant="outline"
          className={btnCls(editor.isActive("bold"))}
          onClick={() => editor.chain().focus().toggleBold().run()}
          disabled={disabled}
        >
          <Bold className="mr-1 size-3.5" />
          加粗
        </Button>
        <Button
          type="button"
          variant="outline"
          className={btnCls(editor.isActive("italic"))}
          onClick={() => editor.chain().focus().toggleItalic().run()}
          disabled={disabled}
        >
          <Italic className="mr-1 size-3.5" />
          斜体
        </Button>
        <Button
          type="button"
          variant="outline"
          className={btnCls(editor.isActive("heading", { level: 2 }))}
          onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
          disabled={disabled}
        >
          <Heading2 className="mr-1 size-3.5" />
          标题
        </Button>
        <Button
          type="button"
          variant="outline"
          className={btnCls(editor.isActive("bulletList"))}
          onClick={() => editor.chain().focus().toggleBulletList().run()}
          disabled={disabled}
        >
          <List className="mr-1 size-3.5" />
          无序列表
        </Button>
        <Button
          type="button"
          variant="outline"
          className={btnCls(editor.isActive("orderedList"))}
          onClick={() => editor.chain().focus().toggleOrderedList().run()}
          disabled={disabled}
        >
          <ListOrdered className="mr-1 size-3.5" />
          有序列表
        </Button>
        <Button type="button" variant="outline" className="h-8 px-2 text-xs" onClick={onPickImage} disabled={disabled}>
          <ImageIcon className="mr-1 size-3.5" />
          图片
        </Button>
        <Button
          type="button"
          variant="outline"
          className="h-8 px-2 text-xs"
          onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
          disabled={disabled}
        >
          <Table2 className="mr-1 size-3.5" />
          表格
        </Button>

        <Button
          type="button"
          variant="outline"
          className="h-8 px-2 text-xs"
          onClick={openCite}
          disabled={disabled || !onSearchCitations}
        >
          <Quote className="mr-1 size-3.5" />
          引用
        </Button>

        <div className="ml-auto text-xs text-gray-500">{isDirty ? "未保存" : "已保存"}</div>
      </div>

      <div className="prose prose-sm max-w-none p-4">
        <EditorContent editor={editor} />
      </div>

      <Dialog open={citeOpen} onOpenChange={setCiteOpen}>
        <DialogContent className="sm:max-w-[760px]">
          <DialogHeader>
            <DialogTitle>插入引用（/cite）</DialogTitle>
          </DialogHeader>
          <div className="flex items-center gap-2">
            <div className="relative w-full">
              <Search className="absolute left-2 top-2.5 size-4 text-gray-400" />
              <Input
                value={citeQuery}
                onChange={(e) => runCiteSearch(e.target.value)}
                placeholder="搜索：标题 / 作者 / DOI / 摘要"
                className="pl-8"
              />
            </div>
            <Button variant="outline" onClick={() => runCiteSearch(citeQuery)} disabled={citeLoading || !citeQuery.trim()}>
              {citeLoading ? "搜索中..." : "搜索"}
            </Button>
          </div>

          <div className="mt-3 rounded-lg border">
            <ScrollArea className="h-[360px]">
              <div className="divide-y">
                {citeItems.map((it) => (
                  <button
                    key={it.id}
                    className="w-full text-left p-3 hover:bg-gray-50"
                    onClick={() => {
                      editor
                        .chain()
                        .focus()
                        .insertCitation({
                          id: it.id,
                          title: it.title,
                          authors: it.authors || undefined,
                          year: it.year || undefined,
                          abstract: it.abstract || undefined,
                        })
                        .run();
                      setCiteOpen(false);
                    }}
                  >
                    <div className="text-sm font-medium text-gray-900">{it.title}</div>
                    <div className="mt-1 text-xs text-gray-600">
                      {[it.authors, it.year ? String(it.year) : ""].filter(Boolean).join(" · ") || "—"}
                    </div>
                    {it.abstract ? <div className="mt-2 line-clamp-2 text-xs text-gray-500">{it.abstract}</div> : null}
                  </button>
                ))}
                {!citeLoading && citeItems.length === 0 ? (
                  <div className="p-6 text-center text-sm text-gray-600">输入关键词搜索 Zotero 文献</div>
                ) : null}
              </div>
            </ScrollArea>
          </div>

          <div className="text-xs text-gray-500">
            提示：在编辑器中输入 <span className="font-mono">/cite</span> 也会自动弹出该窗口。
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

