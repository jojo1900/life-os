import { useEffect, useRef, useState } from "react";
import { Command, CornerDownLeft, X } from "lucide-react";
import { STREAM_TAGS } from "@shared/types";

interface Props {
  open: boolean;
  onClose: () => void;
  onCapture: (tag: string, content: string) => Promise<void>;
}

export function CommandPalette({ open, onClose, onCapture }: Props) {
  const [tag, setTag] = useState<string>("思考");
  const [content, setContent] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!content.trim() || submitting) return;
    setSubmitting(true);
    try {
      await onCapture(tag, content.trim());
      setContent("");
      onClose();
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 pt-24 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-xl border border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <div className="flex items-center gap-2 text-xs font-medium text-zinc-500">
            <Command className="h-3.5 w-3.5" />
            <span>极速捕获 · 直接追加到当日间隙时间流</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-4 space-y-3">
          <div className="flex flex-wrap gap-1.5">
            {STREAM_TAGS.map((t) => (
              <button
                key={t}
                type="button"
                onClick={() => setTag(t)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  tag === t
                    ? "bg-amber-500 text-zinc-950"
                    : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                }`}
              >
                [{t}]
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <input
              ref={inputRef}
              type="text"
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="输入内容，按 Enter 立即写入 Markdown..."
              className="flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2.5 text-sm text-zinc-900 placeholder-zinc-400 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder-zinc-500"
            />
            <button
              type="submit"
              disabled={!content.trim() || submitting}
              className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3.5 py-2.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-40"
            >
              <span>记录</span>
              <CornerDownLeft className="h-3.5 w-3.5" />
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
