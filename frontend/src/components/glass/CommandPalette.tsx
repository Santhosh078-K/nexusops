import React, { useEffect, useMemo, useRef, useState } from "react";
import { CornerDownLeft, Search } from "lucide-react";
import { cn } from "./GlassCard";

export interface CommandItem {
  id: string;
  label: string;
  description?: string;
  group: string;
  icon: React.ElementType;
  action: () => void;
  keywords?: string;
}

export function CommandPalette({
  open,
  onClose,
  items,
  onSearchHosts,
}: {
  open: boolean;
  onClose: () => void;
  items: CommandItem[];
  onSearchHosts?: (query: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (it) =>
        it.label.toLowerCase().includes(q) ||
        (it.description || "").toLowerCase().includes(q) ||
        it.group.toLowerCase().includes(q) ||
        (it.keywords || "").toLowerCase().includes(q)
    );
  }, [items, query]);

  // Manage open/close focus lifecycle cleanly and restore focus on close.
  useEffect(() => {
    if (!open) {
      if (previousFocusRef.current) {
        previousFocusRef.current.focus();
        previousFocusRef.current = null;
      }
      return;
    }

    previousFocusRef.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setQuery("");
    setSelectedIndex(0);

    const timer = window.setTimeout(() => {
      inputRef.current?.focus();
    }, 20);
    return () => {
      window.clearTimeout(timer);
    };
  }, [open]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [query]);

  // Keep keyboard-selected item scrolled into view.
  useEffect(() => {
    if (!open) return;
    itemRefs.current[selectedIndex]?.scrollIntoView({ block: "nearest" });
  }, [open, selectedIndex]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        if (filtered.length === 0) return;
        setSelectedIndex((i) => Math.min(filtered.length - 1, i + 1));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (filtered.length === 0) return;
        setSelectedIndex((i) => Math.max(0, i - 1));
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (filtered[selectedIndex]) {
          filtered[selectedIndex].action();
          onClose();
        } else if (query.trim() && onSearchHosts) {
          onSearchHosts(query.trim());
          onClose();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, filtered, selectedIndex, query, onSearchHosts, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-[70] flex items-start justify-center pt-[12vh] px-4 bg-slate-950/60 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="glass-panel-strong w-full max-w-xl rounded-2xl overflow-hidden nexus-page-enter"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-[var(--nexus-border)]">
          <Search size={16} className="text-sky-500 dark:text-sky-400 shrink-0" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to a module, action, or press Enter to search hosts..."
            aria-label="Search commands and modules"
            className="flex-1 bg-transparent text-sm text-[var(--nexus-text)] placeholder-[var(--nexus-text-subtle)] focus:outline-none"
          />
          <kbd className="px-1.5 py-0.5 rounded bg-slate-500/15 border border-[var(--nexus-border)] text-[10px] text-[var(--nexus-text-muted)] font-mono">
            ESC
          </kbd>
        </div>

        <div
          role="listbox"
          aria-label="Command suggestions"
          className="max-h-[55vh] overflow-y-auto p-2 space-y-1"
        >
          {filtered.length === 0 ? (
            <div className="py-8 text-center space-y-2">
              <div className="text-xs text-[var(--nexus-text-muted)]">
                No matching modules for &ldquo;{query}&rdquo;.
              </div>
              {onSearchHosts && query.trim() && (
                <button
                  onClick={() => {
                    onSearchHosts(query.trim());
                    onClose();
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-500/15 border border-sky-400/35 text-sky-600 dark:text-sky-300 text-xs hover:bg-sky-500/25"
                >
                  Search inventory for &ldquo;{query.trim()}&rdquo; <CornerDownLeft size={12} />
                </button>
              )}
            </div>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon;
              const active = idx === selectedIndex;
              return (
                <button
                  key={item.id}
                  ref={(el) => {
                    itemRefs.current[idx] = el;
                  }}
                  role="option"
                  aria-selected={active}
                  onMouseEnter={() => setSelectedIndex(idx)}
                  onClick={() => {
                    item.action();
                    onClose();
                  }}
                  className={cn(
                    "w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-colors",
                    active
                      ? "bg-sky-500/15 border border-sky-400/35 text-[var(--nexus-text)]"
                      : "border border-transparent text-[var(--nexus-text-muted)] hover:bg-slate-500/10"
                  )}
                >
                  <div className="h-8 w-8 rounded-lg bg-slate-500/10 border border-[var(--nexus-border)] flex items-center justify-center text-sky-500 dark:text-sky-300 shrink-0">
                    <Icon size={15} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-medium text-[var(--nexus-text)] truncate">
                      {item.label}
                    </div>
                    {item.description && (
                      <div className="text-[11px] text-[var(--nexus-text-muted)] truncate">
                        {item.description}
                      </div>
                    )}
                  </div>
                  <span className="text-[10px] uppercase tracking-wider text-[var(--nexus-text-subtle)] shrink-0">
                    {item.group}
                  </span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
