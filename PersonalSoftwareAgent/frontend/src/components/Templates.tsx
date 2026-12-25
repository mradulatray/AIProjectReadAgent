import { useState } from "react";
import { readStored, writeStored } from "../storage";

const KEY = "code-agent.templates.v1";
// [brackets] mark the part to fill in.
const BUILT_IN = [
  "UBA events for [screen], in a table",
  "Compare the API used for [feature] on each platform, in a table",
  "Explain the complete flow of [feature]",
  "Where are errors handled in [screen]?",
];

export function Templates({ draft, onUse }: { draft: string; onUse: (text: string) => void }) {
  const [own, setOwn] = useState<string[]>(() => readStored<string[]>(KEY, []));
  const text = draft.trim();
  const update = (list: string[]) => {
    setOwn(list);
    writeStored(KEY, list);
  };
  return (
    <div className="examples">
      {BUILT_IN.map((t) => (
        <button key={t} type="button" className="example" onClick={() => onUse(t)}>{t}</button>
      ))}
      {own.map((t) => (
        <span key={t} className="example own">
          <button type="button" title={t} onClick={() => onUse(t)}>{t}</button>
          <button type="button" aria-label={`Delete template "${t}"`} title="Delete template" onClick={() => update(own.filter((x) => x !== t))}>×</button>
        </span>
      ))}
      {text && !own.includes(text) && !BUILT_IN.includes(text) && (
        <button type="button" className="example add" onClick={() => update([...own, text])}>+ Save what I typed as a template</button>
      )}
    </div>
  );
}
