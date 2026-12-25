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

// The list is newest first. Pinned conversations go only when nothing else is left.
function dropOldest(list: Conversation[]): Conversation[] {
  const last = list.map((c) => !c.pinned).lastIndexOf(true);
  return list.filter((_, i) => i !== (last > 0 ? last : list.length - 1));
}

function store(list: Conversation[]): Conversation[] {
  let kept = list;
  while (kept.length > MAX_CONVERSATIONS) kept = dropOldest(kept);
  for (;;) {
    try {
      localStorage.setItem(KEY, JSON.stringify(kept));
      return kept;
    } catch {
      if (kept.length <= 1) return kept; // storage unavailable: keep it for this page only
      kept = dropOldest(kept); // storage full: drop the oldest and try again
    }
  }
}

// Each change starts from what is stored, so two open tabs do not overwrite each other.
export function saveConversation(c: Conversation): Conversation[] {
  const all = loadHistory();
  const pinned = all.find((x) => x.id === c.id)?.pinned;
  return store([{ ...c, pinned }, ...all.filter((x) => x.id !== c.id)]);
}
export const togglePin = (id: string) => store(loadHistory().map((x) => (x.id === id ? { ...x, pinned: !x.pinned } : x)));
export const deleteConversation = (id: string) => store(loadHistory().filter((x) => x.id !== id));
export const clearHistory = () => store([]);

export function onHistoryChange(callback: (list: Conversation[]) => void): () => void {
  const listener = (e: StorageEvent) => {
    if (e.key === KEY || e.key === null) callback(loadHistory());
  };
  window.addEventListener("storage", listener);
  return () => window.removeEventListener("storage", listener);
}
