import { useState } from "react";
import { NodeViewWrapper } from "@tiptap/react";
import { ChevronDown, ChevronUp, Quote } from "lucide-react";

export function CitationNodeView(props: any) {
  const attrs = props.node?.attrs || {};
  const title: string = attrs.title || "Untitled";
  const authors: string = attrs.authors || "";
  const year: number | undefined = attrs.year ?? undefined;
  const abstract: string = attrs.abstract || "";
  const [open, setOpen] = useState(false);

  const label = [authors, year ? String(year) : ""].filter(Boolean).join(" · ");

  return (
    <NodeViewWrapper as="span" className="inline-block align-baseline">
      <span
        className="inline-flex items-center gap-1 rounded-md border bg-white px-2 py-0.5 text-xs text-gray-900 hover:bg-gray-50 cursor-pointer select-none"
        title={title}
        onClick={() => setOpen((v) => !v)}
      >
        <Quote className="size-3 text-gray-500" />
        <span className="max-w-[240px] truncate">
          {label ? <span className="text-gray-600">{label}</span> : null}
          {label ? " — " : null}
          <span className="font-medium">{title}</span>
        </span>
        {abstract ? (open ? <ChevronUp className="size-3 text-gray-500" /> : <ChevronDown className="size-3 text-gray-500" />) : null}
      </span>

      {open && abstract ? (
        <span className="mt-1 block max-w-[520px] rounded-lg border bg-gray-50 p-2 text-xs text-gray-800">
          <span className="font-medium text-gray-900">Abstract</span>
          <span className="mt-1 block whitespace-pre-wrap">{abstract}</span>
        </span>
      ) : null}
    </NodeViewWrapper>
  );
}

