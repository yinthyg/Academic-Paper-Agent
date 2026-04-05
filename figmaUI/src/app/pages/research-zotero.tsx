import { useState } from "react";
import { AppHeader } from "../components/app-header";
import { useAuth } from "../lib/auth-context";
import * as api from "../lib/api";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Card } from "../components/ui/card";
import { Checkbox } from "../components/ui/checkbox";
import { ArrowDownWideNarrow, Search } from "lucide-react";

type SearchPaper = api.PaperSearchResult & { key: string };

export function ResearchZotero() {
  const { token, user } = useAuth();
  const [query, setQuery] = useState("");
  const [papers, setPapers] = useState<SearchPaper[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [yearFilter, setYearFilter] = useState<string>("");
  const [sortByCitations, setSortByCitations] = useState<"none" | "desc">("desc");
  const [error, setError] = useState<string | null>(null);

  const canImport = !!user?.is_admin;

  const runSearch = async () => {
    if (!token || !query.trim()) return;
    setLoading(true);
    setError(null);
    setSelected(new Set());
    try {
      const res = await api.paperSearch(token, query.trim(), 20);
      const mapped: SearchPaper[] = res.map((p, idx) => ({
        ...p,
        key: `${p.doi || p.title || idx}`,
      }));
      setPapers(mapped);
    } catch (e) {
      setError(e instanceof Error ? e.message : "搜索失败");
      setPapers([]);
    } finally {
      setLoading(false);
    }
  };

  const toggleSelect = (key: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const runImport = async () => {
    if (!token || !canImport) return;
    const list = papers.filter((p) => selected.has(p.key));
    if (!list.length) return;
    if (!confirm(`确认将选中的 ${list.length} 篇论文导入到 Zotero 并同步到本地索引吗？`)) return;
    setImporting(true);
    setError(null);
    try {
      await api.paperImport(token, list);
      alert("导入并同步完成（请稍后在 RAG 与 /cite 中使用这些文献）。");
    } catch (e) {
      setError(e instanceof Error ? e.message : "导入失败");
    } finally {
      setImporting(false);
    }
  };

  const filtered = papers
    .filter((p) => {
      if (!yearFilter.trim()) return true;
      const y = parseInt(yearFilter.trim(), 10);
      if (!Number.isFinite(y)) return true;
      return (p.year ?? 0) >= y;
    })
    .slice()
    .sort((a, b) => {
      if (sortByCitations !== "desc") return 0;
      const ca = a.citation_count ?? 0;
      const cb = b.citation_count ?? 0;
      return cb - ca;
    });

  return (
    <div className="flex h-screen flex-col bg-white">
      <AppHeader />
      <div className="mx-auto flex w-full max-w-6xl flex-1 flex-col p-6">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-gray-900">文献搜索与导入（Semantic Scholar → Zotero → RAG）</h1>
            <p className="mt-1 text-sm text-gray-600">
              输入关键词，搜索 Semantic Scholar，勾选后一键导入 Zotero，并通过既有同步流程进入本地 RAG 与 /cite 引用。
            </p>
          </div>
          <div className="text-xs text-gray-500">
            当前登录：<span className="font-medium">{user?.username}</span>{" "}
            {user?.is_admin ? "(admin，可执行导入)" : "(普通用户，仅可搜索)"}
          </div>
        </div>

        <Card className="mb-4 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative w-full max-w-lg">
              <Search className="absolute left-2 top-2.5 size-4 text-gray-400" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索：关键词 / 主题（例如：remote sensing super-resolution transformer）"
                className="pl-8"
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    runSearch();
                  }
                }}
              />
            </div>
            <Button onClick={runSearch} disabled={!token || !query.trim() || loading} className="gap-2">
              <Search className="size-4" />
              {loading ? "搜索中..." : "搜索"}
            </Button>
            <div className="ml-auto flex items-center gap-3 text-xs text-gray-600">
              <div className="flex items-center gap-1">
                <span>年份 ≥</span>
                <Input
                  value={yearFilter}
                  onChange={(e) => setYearFilter(e.target.value)}
                  placeholder="例如 2019"
                  className="h-8 w-20 px-2"
                />
              </div>
              <button
                className="inline-flex items-center gap-1 rounded border px-2 py-1 hover:bg-gray-50"
                onClick={() => setSortByCitations((v) => (v === "desc" ? "none" : "desc"))}
              >
                <ArrowDownWideNarrow className="size-3.5" />
                引用数排序：{sortByCitations === "desc" ? "高→低" : "关闭"}
              </button>
            </div>
          </div>
          {error ? (
            <div className="mt-3 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-800">{error}</div>
          ) : null}
        </Card>

        <Card className="flex min-h-0 flex-1 flex-col p-0">
          <div className="flex items-center justify-between border-b px-4 py-2 text-xs text-gray-600">
            <div>
              共 {filtered.length} / {papers.length} 条结果
            </div>
            <div className="flex items-center gap-2">
              <span>已选 {selected.size} 篇</span>
              <Button
                size="sm"
                variant="outline"
                disabled={!canImport || !selected.size || importing}
                onClick={runImport}
              >
                {importing ? "导入中..." : "导入到 Zotero 并同步 RAG"}
              </Button>
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            <table className="min-w-full text-left text-xs">
              <thead className="sticky top-0 bg-gray-50">
                <tr>
                  <th className="w-8 px-3 py-2">
                    <Checkbox
                      checked={!!filtered.length && selected.size === filtered.length}
                      onCheckedChange={(v) => {
                        if (v) {
                          setSelected(new Set(filtered.map((p) => p.key)));
                        } else {
                          setSelected(new Set());
                        }
                      }}
                    />
                  </th>
                  <th className="px-3 py-2">标题</th>
                  <th className="w-40 px-3 py-2">作者</th>
                  <th className="w-28 px-3 py-2">期刊</th>
                  <th className="w-16 px-3 py-2">年份</th>
                  <th className="w-20 px-3 py-2">引用数</th>
                  <th className="w-16 px-3 py-2">PDF</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((p) => (
                  <tr key={p.key} className="border-t hover:bg-gray-50">
                    <td className="px-3 py-2 align-top">
                      <Checkbox checked={selected.has(p.key)} onCheckedChange={() => toggleSelect(p.key)} />
                    </td>
                    <td className="px-3 py-2 align-top">
                      <div className="max-w-xl text-xs font-medium text-gray-900">{p.title}</div>
                      {p.abstract ? (
                        <div className="mt-1 line-clamp-2 text-[11px] text-gray-500">{p.abstract}</div>
                      ) : null}
                    </td>
                    <td className="w-40 px-3 py-2 align-top text-[11px] text-gray-700">
                      {(p.authors || []).slice(0, 4).join(", ")}
                      {p.authors && p.authors.length > 4 ? " et al." : ""}
                    </td>
                    <td className="w-28 px-3 py-2 align-top text-[11px] text-gray-600">{p.journal || "-"}</td>
                    <td className="w-16 px-3 py-2 align-top text-[11px] text-gray-600">{p.year ?? "-"}</td>
                    <td className="w-20 px-3 py-2 align-top text-[11px] text-gray-600">
                      {p.citation_count ?? "-"}
                    </td>
                    <td className="w-16 px-3 py-2 align-top text-[11px] text-gray-600">
                      {p.pdf_url ? (
                        <a
                          href={p.pdf_url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-blue-600 underline"
                        >
                          PDF
                        </a>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                ))}
                {!filtered.length && !loading ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-sm text-gray-500">
                      {papers.length ? "无匹配结果" : "请输入关键词进行搜索"}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}

