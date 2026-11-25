import { FormEvent, useEffect, useRef, useState } from "react";
import { askQuestion, ApiError, getHealth } from "./api";
import { Message as MessageView } from "./components/Message";
import type { HealthResponse, Message, Platform, RepoPlatform, RepoState } from "./types";

const REPO_PLATFORMS: RepoPlatform[] = ["ios", "android", "web"];
const LABELS: Record<RepoPlatform, string> = { ios: "iOS", android: "Android", web: "Web" };
const ALL_LABEL = "iOS + Android + Web";

function repoState(h: HealthResponse | null, p: RepoPlatform): RepoState | undefined {
  return h?.repos[p];
}

const MAX_CHARS = 2000;

const EXAMPLES = [
  "Where is the login API called?",
  "Explain the complete login flow",
  "Where are error responses handled?",
  "How does the app store tokens?",
  "Compare how iOS, Android and Web handle login errors",
];

export default function App() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [platform, setPlatform] = useState<Platform>("all");
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getHealth()
      .then((h) => {
        setHealth(h);
        // Default to all repos when several are configured, or the single platform available.
        const ok = REPO_PLATFORMS.filter((p) => h.repos[p]?.valid);
        setPlatform(ok.length === 1 ? ok[0] : "all");
        setHealthError(null);
      })
      .catch((e: ApiError) => setHealthError(e.message));
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  async function send(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const userMsg: Message = { id: nextId.current++, role: "user", text: q };
    setMessages((m) => [...m, userMsg]);
    setInput("");
    setBusy(true);
    try {
      const response = await askQuestion(q, sessionId, platform);
      if (response.session_id) setSessionId(response.session_id);
      setMessages((m) => [...m, { id: nextId.current++, role: "agent", text: response.answer, response }]);
    } catch (e) {
      const message = e instanceof ApiError ? e.message : "Unexpected error. Check the backend log.";
      setMessages((m) => [...m, { id: nextId.current++, role: "agent", text: "", error: message }]);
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
  }

  function choosePlatform(p: Platform) {
    if (busy || p === platform) return;
    // A conversation belongs to one set of repos, so switching starts a new one.
    setPlatform(p);
    setMessages([]);
    setSessionId(null);
  }

  const validPlatforms = REPO_PLATFORMS.filter((p) => repoState(health, p)?.valid);
  const repoReady = platform === "all" ? validPlatforms.length > 0 : validPlatforms.includes(platform);
  const repoName =
    platform === "all"
      ? validPlatforms.map((p) => `${LABELS[p]}: ${repoState(health, p)?.name}`).join(" · ")
      : repoState(health, platform)?.name;
  const selectedError =
    platform === "all"
      ? REPO_PLATFORMS.map((p) => repoState(health, p)?.error).find(Boolean)
      : repoState(health, platform)?.error;

  return (
    <div className="app">
      <header className="topbar">
        <div className="title">
          <span className="logo" aria-hidden>{"</>"}</span>
          <div>
            <h1>iOS + Android + Web Code Agent</h1>
            <p className="sub">
              {repoReady ? `Repo: ${repoName}` : "Repository not ready"}
            </p>
          </div>
        </div>
        <div className="top-actions">
          <div className="platforms" role="group" aria-label="Platform">
            {(["all", ...REPO_PLATFORMS] as Platform[]).map((p) => (
              <button
                key={p}
                type="button"
                className={`ghost ${platform === p ? "active" : ""}`}
                aria-pressed={platform === p}
                onClick={() => choosePlatform(p)}
                disabled={busy}
              >
                {p === "all" ? ALL_LABEL : LABELS[p]}
              </button>
            ))}
          </div>
          <span className={`status ${repoReady ? "ok" : "bad"}`}>
            {repoReady ? "Ready" : "Not ready"}
          </span>
          <button type="button" className="ghost" onClick={newConversation} disabled={busy || messages.length === 0}>
            New conversation
          </button>
        </div>
      </header>

      {(healthError || (health && !repoReady)) && (
        <div className="banner" role="alert">
          {healthError ?? selectedError?.message ?? "The repository is not configured."}
          {" "}Set <code>IOS_PROJECT_PATH</code> / <code>ANDROID_PROJECT_PATH</code> / <code>WEB_PROJECT_PATH</code> in <code>.env</code> and restart the backend.
        </div>
      )}

      <main className="chat">
        {messages.length === 0 && (
          <div className="empty">
            <h2>Ask about the codebase</h2>
            <p>Claude reads the code (read-only) and explains it with file and line references.</p>
            <div className="examples">
              {EXAMPLES.map((ex) => (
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
  );
}
