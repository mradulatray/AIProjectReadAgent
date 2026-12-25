import type { Conversation } from "./types";

// Saved in this browser only, so other people who can reach the page never see your questions.
const KEY = "code-agent.history.v1";
const MAX_CONVERSATIONS = 100;

export function loadHistory(): Conversation[] {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function store(list: Conversation[]): Conversation[] {
  let kept = list.slice(0, MAX_CONVERSATIONS);
  for (;;) {
    try {
      localStorage.setItem(KEY, JSON.stringify(kept));
      return kept;
    } catch {
      if (kept.length <= 1) return kept; // storage unavailable: keep it for this page only
      kept = kept.slice(0, -1); // storage full: drop the oldest and try again
    }
  }
}

// Each change starts from what is stored, so two open tabs do not overwrite each other.
export const saveConversation = (c: Conversation) => store([c, ...loadHistory().filter((x) => x.id !== c.id)]);
export const deleteConversation = (id: string) => store(loadHistory().filter((x) => x.id !== id));
export const clearHistory = () => store([]);

export function onHistoryChange(callback: (list: Conversation[]) => void): () => void {
  const listener = (e: StorageEvent) => {
    if (e.key === KEY || e.key === null) callback(loadHistory());
  };
  window.addEventListener("storage", listener);
  return () => window.removeEventListener("storage", listener);
}
