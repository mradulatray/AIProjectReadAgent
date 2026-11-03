import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { oneDark, oneLight } from "react-syntax-highlighter/dist/esm/styles/prism";
import { useEffect, useState } from "react";
import type { Message as MessageType } from "../types";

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

function CopyPath({ path, label }: { path: string; label: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="citation"
      title="Copy file reference"
      onClick={() => {
        navigator.clipboard?.writeText(path).then(() => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1200);
        });
      }}
    >
      <code>{label}</code>
      <span className="copy-hint">{copied ? "copied" : "copy"}</span>
    </button>
  );
}

export function Message({ message }: { message: MessageType }) {
  const dark = useIsDark();

  if (message.role === "user") {
    return (
      <div className="row row-user">
        <div className="bubble user">{message.text}</div>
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
              ? `Verified: ${r.citations.length} code reference${r.citations.length === 1 ? "" : "s"}`
              : "No file references in this answer"}
          </div>
        )}
        <div className="markdown">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            components={{
              code({ className, children, ...props }) {
                const match = /language-(\w+)/.exec(className ?? "");
                const text = String(children).replace(/\n$/, "");
                if (!match) {
                  return <code className="inline" {...props}>{children}</code>;
                }
                return (
                  <SyntaxHighlighter
                    language={match[1]}
                    style={dark ? oneDark : oneLight}
                    customStyle={{ margin: "0.5rem 0", borderRadius: 8, fontSize: "0.82rem" }}
                  >
                    {text}
                  </SyntaxHighlighter>
                );
              },
            }}
          >
            {r?.answer ?? message.text}
          </ReactMarkdown>
        </div>
        {r && r.citations.length > 0 && (
          <div className="citations" aria-label="Source references">
            {r.citations.map((c) => {
              const ref = `${c.platform ? c.platform + "/" : ""}${c.path}:${c.start_line}-${c.end_line}`;
              return <CopyPath key={ref} path={ref} label={ref} />;
            })}
          </div>
        )}
      </div>
    </div>
  );
}
