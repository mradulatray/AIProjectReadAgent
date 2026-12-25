import type { Conversation, RepoPlatform } from "../types";

interface Props {
  conversations: Conversation[];
  activeId: string | null;
  labels: Record<RepoPlatform, string>;
  disabled: boolean;
  onOpen: (c: Conversation) => void;
  onDelete: (c: Conversation) => void;
  onClear: () => void;
}

function when(time: number): string {
  const d = new Date(time);
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

export function History({ conversations, activeId, labels, disabled, onOpen, onDelete, onClear }: Props) {
  return (
    <aside className="history" aria-label="History">
      <div className="history-head">
        <h2>History</h2>
        {conversations.length > 0 && (
          <button type="button" className="link" onClick={onClear} disabled={disabled}>Clear all</button>
        )}
      </div>
      {conversations.length === 0 && <p className="history-empty">Your conversations will appear here.</p>}
      <ul>
        {conversations.map((c) => (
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
            <button type="button" className="history-delete" aria-label={`Delete "${c.title}"`} title="Delete" onClick={() => onDelete(c)} disabled={disabled}>
              ×
            </button>
          </li>
        ))}
      </ul>
    </aside>
  );
}
