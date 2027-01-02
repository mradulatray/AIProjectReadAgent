import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, ask, getHealth, getTasks, type AskBody } from "./api";
import { History } from "./components/History";
import { duration, Message as MessageView } from "./components/Message";
import { Templates } from "./components/Templates";
import { Tools } from "./components/Tools";
import { VoiceBar } from "./components/VoiceBar";
import { clearHistory, deleteConversation, loadHistory, onHistoryChange, saveConversation, togglePin } from "./history";
import { readStored, writeStored } from "./storage";
import type { Conversation, HealthResponse, Message, Mode, RepoPlatform, RepoState, Task, TaskRun } from "./types";
import { VOICE_OFF, VoiceConversation, type VoiceView } from "./voice";

const REPO_PLATFORMS: RepoPlatform[] = ["ios", "android", "web", "msite"];
const LABELS: Record<RepoPlatform, string> = { ios: "iOS", android: "Android", web: "Web", msite: "M Site" };
const TITLE = "iOS + Android + Web + M Site Code Agent";

function repoState(h: HealthResponse | null, p: RepoPlatform): RepoState | undefined {
  return h?.repos[p];
}

const MAX_CHARS = 2000;

// Matches the width in styles.css where the history panel covers the chat.
const narrow = () => window.matchMedia("(max-width: 800px)").matches;

const MODE_KEY = "code-agent.mode.v1";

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
  const [tasks, setTasks] = useState<Task[]>([]);
  const [mode, setMode] = useState<Mode>(() => (readStored<Mode>(MODE_KEY, "detailed") === "fast" ? "fast" : "detailed"));
  const [progress, setProgress] = useState<string[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [voiceView, setVoiceView] = useState<VoiceView>(VOICE_OFF);
  const voice = useRef<VoiceConversation | null>(null);
  const abort = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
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
    getTasks().then(setTasks).catch(() => undefined); // an unreachable backend is reported above
  }, []);

  useEffect(() => onHistoryChange(setHistory), []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  // Never leave the microphone or the speech running after the page is gone.
  useEffect(() => () => voice.current?.stop(), []);

  // A typed question or a tool takes over while voice is listening or reading aloud.
  useEffect(() => {
    if (busy && (voiceView.state === "listening" || voiceView.state === "speaking")) voice.current?.pause("Paused while the other question runs.");
  }, [busy, voiceView.state]);

  // Runs a question, or a tool, and saves the conversation as it goes. Returns the answer, or null if there is none.
  async function run(text: string, body: Pick<AskBody, "question" | "task" | "inputs" | "previous_report" | "spoken">, fresh = false, task?: TaskRun): Promise<string | null> {
    if (busy) return null;
    const session = fresh ? null : sessionId;
    const id = (fresh ? null : conversationId) ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const asked: Message[] = [...(fresh ? [] : messages), { id: nextId.current++, role: "user", text }];
    const save = (msgs: Message[], savedSession: string | null) => {
      setMessages(msgs);
      const title = msgs[0].text.replace(/\s+/g, " ").slice(0, 120);
      setHistory(saveConversation({ id, title, platforms: selected, sessionId: savedSession, updatedAt: Date.now(), messages: msgs }));
    };
    setConversationId(id);
    setSessionId(session);
    save(asked, session);
    setInput("");
    setProgress([]);
    setElapsed(0);
    setBusy(true);
    const started = Date.now();
    const seconds = () => Math.round((Date.now() - started) / 1000);
    const timer = setInterval(() => setElapsed(seconds()), 1000);
    const controller = new AbortController();
    abort.current = controller;
    try {
      const response = await ask(
        { ...body, session_id: session, platforms: selected, mode: body.spoken ? "fast" : mode },
        (line) => setProgress((p) => [...p.slice(-3), line]),
        controller.signal,
      );
      const next = response.session_id ?? session;
      setSessionId(next);
      save([...asked, { id: nextId.current++, role: "agent", text: response.answer, response, seconds: seconds(), task }], next);
      return response.answer;
    } catch (e) {
      const message = controller.signal.aborted
        ? "You stopped this question."
        : e instanceof ApiError ? e.message : "Unexpected error. Check the backend log.";
      save([...asked, { id: nextId.current++, role: "agent", text: "", error: message }], session);
      return null;
    } finally {
      clearInterval(timer);
      setBusy(false);
    }
  }

  function send(question: string) {
    const q = question.trim();
    if (q) void run(q, { question: q });
  }

  // The voice loop outlives a render, so it always calls the latest version of this.
  const askSpoken = useRef<(q: string) => Promise<string | null>>(async () => null);
  askSpoken.current = (q) => {
    const question = q.slice(0, MAX_CHARS);
    return run(question, { question, spoken: true });
  };

  function startVoice() {
    voice.current ??= new VoiceConversation((q) => askSpoken.current(q), setVoiceView);
    void voice.current.start();
  }

  function runTask(task: TaskRun, previous?: string) {
    const values = Object.values(task.inputs).map((v) => v.trim()).filter(Boolean);
    const between = task.id === "release_check" ? " → " : "\n";
    const text = `${task.title}${previous ? " (run again)" : ""}: ${values.join(between)}`;
    void run(text, { task: task.id, inputs: task.inputs, previous_report: previous?.slice(0, 100_000) }, true, task);
  }

  function useTemplate(text: string) {
    setInput(text);
    const box = inputRef.current;
    if (!box) return;
    box.focus();
    const start = text.indexOf("[");
    // After React has put the text in the box: select the part to fill in.
    if (start >= 0) requestAnimationFrame(() => box.setSelectionRange(start, text.indexOf("]") + 1));
  }

  function chooseMode(m: Mode) {
    setMode(m);
    writeStored(MODE_KEY, m);
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send(input);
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
          onPin={(c) => setHistory(togglePin(c.id))}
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
            <Templates draft={input} onUse={useTemplate} />
            {tasks.length > 0 && <h2 className="tools-title">Tools</h2>}
            <Tools tasks={tasks} platforms={selected} ready={repoReady} onRun={(t) => runTask(t)} />
          </div>
        )}
        {messages.map((m) => (
          <MessageView
            key={m.id}
            message={m}
            onRunAgain={m.task && !busy && repoReady ? () => runTask(m.task!, m.response?.answer) : undefined}
          />
        ))}
        {busy && (
          <div className="row">
            <div className="bubble agent loading" role="status" aria-live="polite">
              <span className="dot" /><span className="dot" /><span className="dot" />
              <div className="loading-text">
                <div>Claude is reading the code… {duration(elapsed)}</div>
                {progress.map((line, i) => <div key={i} className="progress-line">{line}</div>)}
              </div>
              <button type="button" className="ghost stop" onClick={() => abort.current?.abort()}>Stop</button>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </main>

      <form className="composer" onSubmit={onSubmit}>
        {voiceView.state !== "off" && (
          <VoiceBar
            view={voiceView}
            busy={busy}
            onListen={() => voice.current?.listen()}
            onContinue={startVoice}
            onEnd={() => voice.current?.stop()}
            onVoiceChange={() => void voice.current?.preview(voiceView.state)}
          />
        )}
        <textarea
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value.slice(0, MAX_CHARS))}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(input);
            }
          }}
          placeholder={messages[messages.length - 1]?.response?.status === "needs_clarification" ? "Answer the questions above…" : repoReady ? "Ask about a screen, API, model or file…" : "Configure the repository first"}
          rows={2}
          disabled={!repoReady}
          aria-label="Question"
        />
        <div className="composer-foot">
          <span className="count">{input.length}/{MAX_CHARS}</span>
          <div className="modes" role="group" aria-label="Answer mode">
            {(["fast", "detailed"] as Mode[]).map((m) => (
              <button
                key={m}
                type="button"
                className={`ghost ${mode === m ? "active" : ""}`}
                aria-pressed={mode === m}
                title={m === "fast" ? "Quicker and cheaper, for simple questions" : "Most thorough, for complex questions and tools"}
                onClick={() => chooseMode(m)}
                disabled={busy}
              >
                {m === "fast" ? "Fast" : "Detailed"}
              </button>
            ))}
          </div>
          {voiceView.state === "off" && (
            <button
              type="button"
              className="ghost"
              title="Talk with the agent hands-free. Voice uses Fast mode and gives short spoken answers."
              onClick={startVoice}
              disabled={busy || !repoReady}
            >
              Voice
            </button>
          )}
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
