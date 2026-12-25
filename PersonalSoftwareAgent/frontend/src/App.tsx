import { FormEvent, useEffect, useRef, useState } from "react";
import { askQuestion, ApiError, getHealth } from "./api";
import { History } from "./components/History";
import { Message as MessageView } from "./components/Message";
import { clearHistory, deleteConversation, loadHistory, onHistoryChange, saveConversation } from "./history";
import type { Conversation, HealthResponse, Message, RepoPlatform, RepoState } from "./types";

const REPO_PLATFORMS: RepoPlatform[] = ["ios", "android", "web", "msite"];
const LABELS: Record<RepoPlatform, string> = { ios: "iOS", android: "Android", web: "Web", msite: "M Site" };
const TITLE = "iOS + Android + Web + M Site Code Agent";

function repoState(h: HealthResponse | null, p: RepoPlatform): RepoState | undefined {
  return h?.repos[p];
}

const MAX_CHARS = 2000;

// Matches the width in styles.css where the history panel covers the chat.
const narrow = () => window.matchMedia("(max-width: 800px)").matches;

const EXAMPLES = [
  "Where is the login API called?",
  "Explain the complete login flow",
  "Where are error responses handled?",
  "How does the app store tokens?",
];

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [selected, setSelected] = useState<RepoPlatform[]>(["ios"]);
  const [history, setHistory] = useState<Conversation[]>(loadHistory);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(() => !narrow());
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getHealth()
      .then((h) => {
        setHealth(h);
        // Start with every platform that is ready to use.
        const ok = REPO_PLATFORMS.filter((p) => h.repos[p]?.valid);
        if (ok.length > 0) setSelected(ok);
        setHealthError(null);
      })
      .catch((e: ApiError) => setHealthError(e.message));
  }, []);

  useEffect(() => onHistoryChange(setHistory), []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  async function send(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const userMsg: Message = { id: nextId.current++, role: "user", text: q };
    const asked = [...messages, userMsg];
    const id = conversationId ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const save = (msgs: Message[], session: string | null) => {
      setMessages(msgs);
      const title = msgs[0].text.slice(0, 120);
      setHistory(saveConversation({ id, title, platforms: selected, sessionId: session, updatedAt: Date.now(), messages: msgs }));
    };
    setConversationId(id);
    save(asked, sessionId);
    setInput("");
    setBusy(true);
    try {
      const response = await askQuestion(q, sessionId, selected);
      const session = response.session_id ?? sessionId;
      setSessionId(session);
      save([...asked, { id: nextId.current++, role: "agent", text: response.answer, response }], session);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Unexpected error. Check the backend log.";
      save([...asked, { id: nextId.current++, role: "agent", text: "", error: message }], sessionId);
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    void send(input);
  }

  function newConversation() {
    if (busy) return;
    setMessages([]);
    setInput("");
    setSessionId(null);
    setConversationId(null);
  }

  function openConversation(c: Conversation) {
    if (busy) return;
    nextId.current = Math.max(0, ...c.messages.map((m) => m.id)) + 1;
    setMessages(c.messages);
    setSelected(c.platforms);
    setSessionId(c.sessionId);
    setConversationId(c.id);
    setInput("");
    if (narrow()) setShowHistory(false);
  }

  function removeConversation(c: Conversation) {
    if (busy || !window.confirm(`Delete "${c.title}" from history?`)) return;
    setHistory(deleteConversation(c.id));
    if (c.id === conversationId) newConversation();
  }

  function removeAll() {
    if (busy || !window.confirm("Delete all conversations from history?")) return;
    setHistory(clearHistory());
    newConversation();
  }

  function togglePlatform(p: RepoPlatform) {
    if (busy) return;
    const next = REPO_PLATFORMS.filter((x) => (x === p ? !selected.includes(x) : selected.includes(x)));
    if (next.length === 0) return; // at least one platform stays selected
    // A conversation belongs to one set of repos, so changing the selection starts a new one.
    setSelected(next);
    setMessages([]);
    setSessionId(null);
    setConversationId(null);
  }

  const notReady = selected.filter((p) => !repoState(health, p)?.valid);
  const repoReady = notReady.length === 0;
  const repoName = selected.map((p) => `${LABELS[p]}: ${repoState(health, p)?.name}`).join(" · ");
  const selectedError = notReady.map((p) => repoState(health, p)?.error).find(Boolean);
  const names = selected.map((p) => LABELS[p]);
  const examples =
    names.length > 1
      ? [...EXAMPLES, `Compare how ${names.slice(0, -1).join(", ")} and ${names[names.length - 1]} handle login errors`]
      : EXAMPLES;

  return (
    <div className="app">
      <header className="topbar">
        <div className="title">
          <span className="logo" aria-hidden>{"</>"}</span>
          <div>
            <h1>{TITLE}</h1>
            <p className="sub">
              {repoReady ? `Repo: ${repoName}` : "Repository not ready"}
            </p>
          </div>
        </div>
        <div className="top-actions">
          <div className="platforms" role="group" aria-label="Platforms to search (select one or more)">
            {REPO_PLATFORMS.map((p) => (
              <button
                key={p}
                type="button"
                className={`ghost ${selected.includes(p) ? "active" : ""}`}
                aria-pressed={selected.includes(p)}
                onClick={() => togglePlatform(p)}
                disabled={busy}
              >
                {selected.includes(p) ? "✓ " : ""}{LABELS[p]}
              </button>
            ))}
          </div>
          <span className={`status ${repoReady ? "ok" : "bad"}`}>
            {repoReady ? "Ready" : "Not ready"}
          </span>
          <button type="button" className="ghost" aria-pressed={showHistory} onClick={() => setShowHistory((s) => !s)}>
            {showHistory ? "Hide history" : "History"}
          </button>
          <button type="button" className="ghost" onClick={newConversation} disabled={busy || messages.length === 0}>
            New conversation
          </button>
        </div>
      </header>

      {(healthError || (health && !repoReady)) && (
        <div className="banner" role="alert">
          {healthError ?? selectedError?.message ?? "The repository is not configured."}
          {" "}Set <code>IOS_PROJECT_PATH</code> / <code>ANDROID_PROJECT_PATH</code> / <code>WEB_PROJECT_PATH</code> / <code>MSITE_PROJECT_PATH</code> in <code>.env</code> and restart the backend.
        </div>
      )}

      <div className="body">
      {showHistory && (
        <History
          conversations={history}
          activeId={conversationId}
          labels={LABELS}
          disabled={busy}
          onOpen={openConversation}
          onDelete={removeConversation}
          onClear={removeAll}
        />
      )}
      <div className="column">
      <main className="chat">
        {messages.length === 0 && (
          <div className="empty">
            <h2>Ask about the codebase</h2>
            <p>Claude reads the code (read-only) and explains it with file and line references.</p>
            <div className="examples">
              {examples.map((ex) => (
                <button key={ex} type="button" className="example" onClick={() => void send(ex)} disabled={!repoReady || busy}>
                  {ex}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <MessageView key={m.id} message={m} />
        ))}
        {busy && (
          <div className="row">
            <div className="bubble agent loading" role="status" aria-live="polite">
              <span className="dot" /><span className="dot" /><span className="dot" />
              <span className="loading-text">Claude is reading the code… this can take a minute</span>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </main>

      <form className="composer" onSubmit={onSubmit}>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value.slice(0, MAX_CHARS))}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(input);
            }
          }}
          placeholder={messages[messages.length - 1]?.response?.status === "needs_clarification" ? "Answer the questions above…" : repoReady ? "Ask about a screen, API, model or file…" : "Configure the repository first"}
          rows={2}
          disabled={!repoReady}
          aria-label="Question"
        />
        <div className="composer-foot">
          <span className="count">{input.length}/{MAX_CHARS}</span>
          <button type="submit" className="send" disabled={busy || !repoReady || !input.trim()}>
            {busy ? "Working…" : "Send"}
          </button>
        </div>
      </form>
      </div>
      </div>
    </div>
  );
}
