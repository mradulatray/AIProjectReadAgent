import { ReactNode, useEffect, useState } from "react";
import { download } from "../export";
import { DiagramViewer } from "./DiagramViewer";

const ALT = "Flow diagram. The table below it lists the steps.";

// Text planted in a repo could make a diagram load something from another site, so anything beyond plain boxes and
// arrows is shown as text: settings, image shapes, HTML other than <br>, addresses, and math (KaTeX).
const UNSAFE = /^\s*---|%%\{|@\{|url\s*\(|@import|<\s*(?!br\s*\/?>)[a-z!/]|https?:|\$\$|^\s*click\s/im;
let counter = 0;

async function toSvg(source: string, dark: boolean): Promise<string> {
  const { default: mermaid } = await import("mermaid"); // large, so it is loaded only when needed
  mermaid.initialize({
    startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default", suppressErrorRendering: true,
    htmlLabels: false, flowchart: { htmlLabels: false },
  });
  const { svg } = await mermaid.render(`diagram-${++counter}`, source);
  // Mermaid sets the width to 100%, which means nothing inside <img>: use the real size.
  const root = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  const [, , width, height] = (root.getAttribute("viewBox") ?? "").split(/[\s,]+/);
  if (!width || !height) throw new Error("The diagram has no size.");
  root.setAttribute("width", width);
  root.setAttribute("height", height);
  return new XMLSerializer().serializeToString(root);
}

/** Shown as an image, because an SVG inside <img> cannot run scripts or load anything. */
export function Diagram({ source, dark, fallback }: { source: string; dark: boolean; fallback: ReactNode }) {
  const [svg, setSvg] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let current = true;
    setFailed(false);
    if (UNSAFE.test(source)) {
      setFailed(true);
      return;
    }
    toSvg(source, dark).then((s) => current && setSvg(s)).catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [source, dark]);

  if (failed) return <><p className="hint">This diagram could not be drawn, so here is its text.</p>{fallback}</>;
  if (!svg) return <p className="hint">Drawing the diagram…</p>;
  const src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  return (
    <div className="diagram">
      <div className="table-actions">
        <button type="button" className="link" onClick={() => setOpen(true)}>Full screen</button>
        <button type="button" className="link" onClick={() => download("flow.svg", svg, "image/svg+xml")}>Download diagram</button>
      </div>
      <div className="table-scroll">
        <button type="button" className="diagram-open" title="Open in full screen" onClick={() => setOpen(true)}><img src={src} alt={ALT} /></button>
      </div>
      {open && <DiagramViewer src={src} alt={ALT} onClose={() => setOpen(false)} />}
    </div>
  );
}
