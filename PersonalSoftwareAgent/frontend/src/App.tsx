import { ClipboardEvent, DragEvent, FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, ask, getHealth, getTasks, type AskBody } from "./api";
import { History } from "./components/History";
import { duration, Markdown, Message as MessageView } from "./components/Message";
import { Schedules } from "./components/Schedules";
import { Templates } from "./components/Templates";
import { Tools } from "./components/Tools";
import { VoiceBar } from "./components/VoiceBar";
import { clearHistory, deleteConversation, loadHistory, onHistoryChange, saveConversation, togglePin } from "./history";
import { MAX_SCREENSHOTS, readScreenshot, type Screenshot } from "./images";
import { readStored, writeStored } from "./storage";
import type { Conversation, HealthResponse, Message, Mode, RepoPlatform, RepoState, Schedule, Task, TaskRun } from "./types";
import { VOICE_OFF, VoiceConversation, chosenLanguage, type VoiceView } from "./voice";

const REPO_PLATFORMS: RepoPlatform[] = ["ios", "android", "web", "msite"];
const LABELS: Record<RepoPlatform, string> = { ios: "iOS", android: "Android", web: "Web", msite: "M Site" };
const TITLE = "iOS + Android + Web + M Site Code Agent";

function repoState(h: HealthResponse | null, p: RepoPlatform): RepoState | undefined {
  return h?.repos[p];
}

const MAX_CHARS = 2000;

// Matches the width in styles.css where the history panel covers the chat.
const narrow = () => window.matchMedia("(max-width: 800px)").matches;

const DRAFT_EVERY_MS = 100; // how often a growing answer is drawn again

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
  const [draft, setDraft] = useState(""); // the answer being written
  const [screenshots, setScreenshots] = useState<Screenshot[]>([]);
  const [imageError, setImageError] = useState<string | null>(null);
  const [schedulesVersion, setSchedulesVersion] = useState(0);
  const spokenRun = useRef(false); // the running question came from the voice conversation
  const [elapsed, setElapsed] = useState(0);
  const [voiceView, setVoiceView] = useState<VoiceView>(VOICE_OFF);
  const voice = useRef<VoiceConversation | null>(null);
  const abort = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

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

  // Go to the end for a new question. A growing or finished answer is followed only by a reader who is at the end.
  useEffect(() => {
    const end = endRef.current;
    if (!end) return;
    const asked = busy && !draft;
    if (asked || end.getBoundingClientRect().top < window.innerHeight + 200) end.scrollIntoView({ behavior: asked ? "smooth" : "auto", block: "end" });
  }, [messages, busy, draft]);

  // Never leave the microphone or the speech running after the page is gone.
  useEffect(() => () => voice.current?.stop(), []);

  // A typed question or a tool takes over while voice is listening or reading aloud.
  useEffect(() => {
    if (busy && !spokenRun.current && (voiceView.state === "listening" || voiceView.state === "speaking")) voice.current?.pause("Paused while the other question runs.");
  }, [busy, voiceView.state]);

  // Runs a question, or a tool, and saves the conversation as it goes. Returns the answer, or null if there is none.
  async function run(text: string, body: Pick<AskBody, "question" | "task" | "inputs" | "previous_report" | "spoken" | "language" | "images">, fresh = false, task?: TaskRun, extra: { thumbs?: string[]; onDraft?: (text: string) => void } = {}): Promise<string | null> {
    if (busy) return null;
    const session = fresh ? null : sessionId;
    const id = (fresh ? null : conversationId) ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const asked: Message[] = [...(fresh ? [] : messages), { id: nextId.current++, role: "user", text, thumbs: extra.thumbs }];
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
    setDraft("");
    setElapsed(0);
    spokenRun.current = !!body.spoken;
    setBusy(true);
    const started = Date.now();
    const seconds = () => Math.round((Date.now() - started) / 1000);
    const timer = setInterval(() => setElapsed(seconds()), 1000);
    const controller = new AbortController();
    abort.current = controller;
    let written = "";
    let drawing: ReturnType<typeof setTimeout> | undefined;
    const onDraft = (text: string) => {
      written = text;
      extra.onDraft?.(text);
      drawing ??= setTimeout(() => {
        drawing = undefined;
        setDraft(written);
      }, DRAFT_EVERY_MS);
    };
    try {
      const response = await ask(
        { ...body, session_id: session, platforms: selected, mode: body.spoken ? "fast" : mode },
        { onProgress: (line) => setProgress((p) => [...p.slice(-3), line]), onDraft },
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
      const partial: Message[] = written ? [{ id: nextId.current++, role: "agent", text: written }] : [];
      save([...asked, ...partial, { id: nextId.current++, role: "agent", text: "", error: message }], session);
      return null;
    } finally {
      clearInterval(timer);
      clearTimeout(drawing);
      setDraft("");
      setBusy(false);
    }
  }

  function send(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    const images = screenshots.length ? { images: screenshots.map((s) => s.data) } : {};
    void run(q, { question: q, ...images }, false, undefined, { thumbs: screenshots.length ? screenshots.map((s) => s.thumb) : undefined });
    setScreenshots([]);
  }

  async function addScreenshots(files: Iterable<File>) {
    const images = [...files].filter((f) => f.type.startsWith("image/"));
    if (images.length === 0) return;
    try {
      const read = await Promise.all(images.map(readScreenshot));
      setImageError(screenshots.length + read.length > MAX_SCREENSHOTS ? `At most ${MAX_SCREENSHOTS} screenshots per question.` : null);
      setScreenshots((all) => [...all, ...read].slice(0, MAX_SCREENSHOTS));
    } catch {
      setImageError("This image could not be read. Use a PNG or JPEG.");
    }
  }

  function onPaste(e: ClipboardEvent) {
    // Copied text, for example from Excel, can come with a picture of itself: then only the text is wanted.
    if (e.clipboardData.files.length === 0 || e.clipboardData.types.includes("text/plain")) return;
    e.preventDefault();
    void addScreenshots(e.clipboardData.files);
  }

  function onDrop(e: DragEvent) {
    if (e.dataTransfer.files.length === 0) return;
    e.preventDefault();
    void addScreenshots(e.dataTransfer.files);
  }

  // The voice loop outlives a render, so it always calls the latest version of this.
  const askSpoken = useRef<(q: string, onDraft: (text: string) => void) => Promise<string | null>>(async () => null);
  askSpoken.current = (q, onDraft) => {
    const question = q.slice(0, MAX_CHARS);
    return run(question, { question, spoken: true, language: chosenLanguage() }, false, undefined, { onDraft });
  };

  function startVoice() {
    voice.current ??= new VoiceConversation((q, onDraft) => askSpoken.current(q, onDraft), setVoiceView);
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

  function openReport(s: Schedule, changesOnly: boolean) {
    if (busy || !s.response) return;
    const inputs = Object.values(s.inputs).filter(Boolean).join("\n");
    const answer = changesOnly && s.changes ? s.changes : s.response.answer;
    const task = { id: s.task, title: s.title, inputs: s.inputs };
    setMessages([
      { id: nextId.current++, role: "user", text: `${s.title} (weekly${changesOnly ? ", changes only" : ""}): ${inputs}` },
      // "Run again and compare" needs the whole report.
      { id: nextId.current++, role: "agent", text: answer, response: { ...s.response, answer }, task: changesOnly ? undefined : task },
    ]);
    setSelected(s.platforms);
    setSessionId(s.response.session_id ?? null);
    setConversationId(null);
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
            <Tools tasks={tasks} platforms={selected} ready={repoReady} onRun={(t) => runTask(t)} onScheduled={() => setSchedulesVersion((v) => v + 1)} />
            <Schedules labels={LABELS} version={schedulesVersion} onOpen={openReport} />
          </div>
        )}
        {messages.map((m) => (
          <MessageView
            key={m.id}
            message={m}
            onRunAgain={m.task && !busy && repoReady ? () => runTask(m.task!, m.response?.answer) : undefined}
          />
        ))}
        {busy && draft && (
          <div className="row">
            <div className="bubble agent"><Markdown text={draft} live /></div>
          </div>
        )}
        {busy && (
          <div className="row">
            <div className="bubble agent loading" role="status" aria-live="polite">
              <span className="dot" /><span className="dot" /><span className="dot" />
              <div className="loading-text">
                <div>{draft ? "Claude is writing…" : "Claude is reading the code…"} {duration(elapsed)}</div>
                {!draft && progress.map((line, i) => <div key={i} className="progress-line">{line}</div>)}
              </div>
              <button type="button" className="ghost stop" onClick={() => abort.current?.abort()}>Stop</button>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </main>

      <form className="composer" onSubmit={onSubmit} onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
        {voiceView.state !== "off" && (
          <VoiceBar
            view={voiceView}
            busy={busy}
            onListen={() => {
              if (busy) abort.current?.abort(); // the rest of the reply is no longer wanted
              voice.current?.listen();
            }}
            onContinue={startVoice}
            onEnd={() => voice.current?.stop()}
            onVoiceChange={() => void voice.current?.preview(voiceView.state)}
            onLanguageChange={() => {
              if (!busy) startVoice();
            }}
          />
        )}
        {(screenshots.length > 0 || imageError) && (
          <div className="thumbs">
            {screenshots.map((s, i) => (
              <span key={i} className="thumb">
                <img src={s.thumb} alt={`Screenshot ${i + 1}`} />
                <button type="button" aria-label={`Remove screenshot ${i + 1}`} onClick={() => setScreenshots((all) => all.filter((_, n) => n !== i))}>×</button>
              </span>
            ))}
            {imageError && <span className="hint" role="alert">{imageError}</span>}
          </div>
        )}
        <textarea
          onPaste={onPaste}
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
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            hidden
            onChange={(e) => {
              void addScreenshots([...(e.target.files ?? [])]);
              e.target.value = ""; // so the same file can be chosen again
            }}
          />
          <button
            type="button"
            className="ghost"
            title="Attach screenshots. You can also paste them or drop them here."
            onClick={() => fileRef.current?.click()}
            disabled={busy || !repoReady || screenshots.length >= MAX_SCREENSHOTS}
          >
            Screenshot
          </button>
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
