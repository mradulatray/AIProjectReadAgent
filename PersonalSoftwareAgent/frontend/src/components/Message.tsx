import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { oneDark, oneLight } from "react-syntax-highlighter/dist/esm/styles/prism";
import { memo, ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, openFile } from "../api";
import { copy, download, tableRows, toCsv, toHtml, toTsv } from "../export";
import type { Citation, Message as MessageType } from "../types";
import { Diagram } from "./Diagram";

const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");

function useIsDark(): boolean {
  const [dark, setDark] = useState(darkQuery.matches);
  useEffect(() => {
    const onChange = (e: MediaQueryListEvent) => setDark(e.matches);
    darkQuery.addEventListener("change", onChange);
    return () => darkQuery.removeEventListener("change", onChange);
  }, []);
  return dark;
}

// Shows a short result on the button itself, then restores the label.
function ActionButton({ label, done, run }: { label: string; done: string; run: () => Promise<unknown> | void }) {
  const [note, setNote] = useState<string | null>(null);
  return (
    <button
      type="button"
      className="link"
      onClick={async () => {
        try {
          await run();
          setNote(done);
        } catch {
          setNote("Did not work");
        }
        setTimeout(() => setNote(null), 1500);
      }}
    >
      {note ?? label}
    </button>
  );
}

function Table({ children }: { children?: ReactNode }) {
  const ref = useRef<HTMLTableElement>(null);
  const rows = () => tableRows(ref.current!);
  return (
    <div className="table-block">
      <div className="table-actions">
        <ActionButton label="Copy table" done="Copied" run={() => copy(toTsv(rows()), toHtml(rows()))} />
        <ActionButton label="Download for Excel" done="Downloaded" run={() => download("table.csv", toCsv(rows()), "text/csv;charset=utf-8")} />
      </div>
      <div className="table-scroll"><table ref={ref}>{children}</table></div>
    </div>
  );
}

const reference = (c: Citation) => `${c.platform ? c.platform + "/" : ""}${c.path}:${c.start_line}`;

function OpenFile({ citation: c, label, className }: { citation: Citation; label: ReactNode; className: string }) {
  const [error, setError] = useState<string | null>(null);
  return (
    <button
      type="button"
      className={className}
      title={error ?? "Open in editor (Option-click to copy the path)"}
      onClick={(e) => {
        if (e.altKey) {
          void copy(reference(c)).catch(() => undefined);
          return;
        }
        openFile(c.platform ?? "ios", c.path, c.start_line)
          .then(() => setError(null))
          .catch((err: ApiError) => setError(err.message));
      }}
    >
      <code>{label}</code>
      {error && <span className="open-error">{error}</span>}
    </button>
  );
}

function findCitation(text: string, citations: Citation[]): Citation | undefined {
  const match = /^(.+?):(\d+)(?:-\d+)?$/.exec(text);
  if (!match) return undefined;
  const [, path, line] = match;
  return citations.find((c) => c.start_line === Number(line) && (path === c.path || path === `${c.platform}/${c.path}`));
}

function details(message: MessageType): string {
  const r = message.response;
  return [
    r?.mode && (r.mode === "fast" ? "Fast" : "Detailed"),
    message.seconds !== undefined && duration(message.seconds),
    typeof r?.cost_usd === "number" && `about $${r.cost_usd.toFixed(2)} of Claude usage`,
  ].filter(Boolean).join(" · ");
}

export const duration = (s: number) => (s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`);

const NO_CITATIONS: Citation[] = [];

/** `live`: the text is still being written, so a diagram may be incomplete. */
export function Markdown({ text: source, citations = NO_CITATIONS, live = false }: { text: string; citations?: Citation[]; live?: boolean }) {
  const dark = useIsDark();
  // Stable between renders, so tables and buttons keep their state while the page updates.
  const components = useMemo<Components>(() => ({
    table: ({ children }) => <Table>{children}</Table>,
    // Never load images from an answer: text planted in a repo could use one to send code to another site.
    img: ({ alt }) => <>{alt}</>,
    code({ className, children, ...props }) {
      const match = /language-(\w+)/.exec(className ?? "");
      const text = String(children).replace(/\n$/, "");
      if (!match) {
        const citation = findCitation(text, citations);
        if (citation) return <OpenFile citation={citation} label={text} className="inline-ref" />;
        return <code className="inline" {...props}>{children}</code>;
      }
      const highlighted = (
        <SyntaxHighlighter
          language={match[1]}
          style={dark ? oneDark : oneLight}
          customStyle={{ margin: "0.5rem 0", borderRadius: 8, fontSize: "0.82rem" }}
        >
          {text}
        </SyntaxHighlighter>
      );
      return match[1] === "mermaid" && !live ? <Diagram source={text} dark={dark} fallback={highlighted} /> : highlighted;
    },
  }), [dark, citations, live]);

  return (
    <div className="markdown">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{source}</ReactMarkdown>
    </div>
  );
}

// Memoised, so long answers are not drawn again for every part of a new one.
export const Message = memo(function Message({ message, onRunAgain }: { message: MessageType; onRunAgain?: () => void }) {
  if (message.role === "user") {
    return (
      <div className="row row-user">
        <div className="bubble user">
          {message.text}
          {message.thumbs && <div className="thumbs">{message.thumbs.map((t, i) => <img key={i} src={t} alt={`Screenshot ${i + 1}`} />)}</div>}
        </div>
      </div>
    );
  }

  if (message.error) {
    return (
      <div className="row">
        <div className="bubble agent error" role="alert">
          <strong>Could not answer.</strong> {message.error}
        </div>
      </div>
    );
  }

  const r = message.response;
  return (
    <div className="row">
      <div className="bubble agent">
        {r?.status === "needs_clarification" && (
          <div className="badge unverified">
            {`Need more detail (confidence ${r.confidence ?? "?"}%) — please reply`}
          </div>
        )}
        {r && r.status !== "needs_clarification" && (
          <div className={`badge ${r.verified ? "verified" : "unverified"}`}>
            {r.verified
              ? `Backed by ${r.citations.length} code reference${r.citations.length === 1 ? "" : "s"}`
              : "No code references for this answer"}
          </div>
        )}
        <Markdown text={r?.answer ?? message.text} citations={r?.citations} />
        {r && r.citations.length > 0 && (
          <details className="sources">
            <summary>Sources ({r.citations.length})</summary>
            <div className="citations">
              {r.citations.map((c) => {
                const ref = `${reference(c)}-${c.end_line}`;
                return <OpenFile key={ref} citation={c} label={ref} className="citation" />;
              })}
            </div>
          </details>
        )}
        {r && (
          <div className="answer-foot">
            <span>{details(message)}</span>
            <ActionButton label="Copy answer" done="Copied" run={() => copy(r.answer)} />
            <ActionButton label="Download" done="Downloaded" run={() => download("answer.md", r.answer, "text/markdown;charset=utf-8")} />
            {onRunAgain && <button type="button" className="link" onClick={onRunAgain}>Run again and compare</button>}
          </div>
        )}
      </div>
    </div>
  );
});
