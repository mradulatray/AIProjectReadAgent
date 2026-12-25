import { useState } from "react";
import type { Conversation, RepoPlatform } from "../types";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  labels: Record<RepoPlatform, string>;
  disabled: boolean;
  onOpen: (c: Conversation) => void;
  onPin: (c: Conversation) => void;
  onDelete: (c: Conversation) => void;
  onClear: () => void;
}

function when(time: number): string {
  const d = new Date(time);
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

export function History({ conversations, activeId, labels, disabled, onOpen, onPin, onDelete, onClear }: Props) {
  const [query, setQuery] = useState("");
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const found = conversations.filter((c) => {
    if (words.length === 0) return true;
    const text = [c.title, ...c.messages.map((m) => m.text)].join("\n").toLowerCase();
    return words.every((w) => text.includes(w));
  });
  const shown = [...found.filter((c) => c.pinned), ...found.filter((c) => !c.pinned)];
  return (
    <aside className="history" aria-label="History">
      <div className="history-head">
        <h2>History</h2>
        {conversations.length > 0 && (
          <button type="button" className="link" onClick={onClear} disabled={disabled}>Clear all</button>
        )}
      </div>
      {conversations.length === 0 && <p className="history-empty">Your conversations will appear here.</p>}
      {conversations.length > 0 && (
        <input
          type="search"
          className="history-search"
          placeholder="Search history"
          aria-label="Search history"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      )}
      {conversations.length > 0 && shown.length === 0 && <p className="history-empty">Nothing found.</p>}
      <ul>
        {shown.map((c) => (
          <li key={c.id} className={c.id === activeId ? "active" : ""}>
            <button
              type="button"
              className="history-item"
              title={c.title}
              aria-current={c.id === activeId}
              onClick={() => onOpen(c)}
              disabled={disabled}
            >
              <span className="history-title">{c.title}</span>
              <span className="history-meta">{when(c.updatedAt)} · {c.platforms.map((p) => labels[p]).join(", ")}</span>
            </button>
            <button
              type="button"
              className={`history-pin ${c.pinned ? "on" : ""}`}
              aria-pressed={!!c.pinned}
              aria-label={`Pin "${c.title}"`}
              title={c.pinned ? "Unpin" : "Pin to top"}
              onClick={() => onPin(c)}
              disabled={disabled}
            >
              {c.pinned ? "★" : "☆"}
            </button>
            <button type="button" className="history-delete" aria-label={`Delete "${c.title}"`} title="Delete" onClick={() => onDelete(c)} disabled={disabled}>
              ×
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}
