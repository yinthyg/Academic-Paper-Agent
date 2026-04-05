import { Node, mergeAttributes } from "@tiptap/core";
import { ReactNodeViewRenderer } from "@tiptap/react";
import { CitationNodeView } from "./CitationNodeView";

export type CitationAttrs = {
  id?: number;
  title: string;
  authors?: string;
  year?: number;
  abstract?: string;
};

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    citation: {
      insertCitation: (attrs: CitationAttrs) => ReturnType;
    };
  }
}

export const CitationExtension = Node.create({
  name: "citation",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,

  addAttributes() {
    return {
      id: { default: null },
      title: { default: "" },
      authors: { default: "" },
      year: { default: null },
      abstract: { default: "" },
    };
  },

  parseHTML() {
    return [
      {
        tag: "span[data-citation]",
      },
    ];
  },

  renderHTML({ HTMLAttributes }) {
    return [
      "span",
      mergeAttributes(HTMLAttributes, {
        "data-citation": "true",
        class:
          "inline-flex items-center rounded-md border bg-white px-2 py-0.5 text-xs text-gray-900 hover:bg-gray-50",
      }),
      `${HTMLAttributes["data-title"] || "citation"}`,
    ];
  },

  addNodeView() {
    return ReactNodeViewRenderer(CitationNodeView);
  },

  addCommands() {
    return {
      insertCitation:
        (attrs) =>
        ({ commands }) => {
          return commands.insertContent({
            type: this.name,
            attrs,
          });
        },
    };
  },
});

