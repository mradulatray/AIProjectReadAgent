import { FormEvent, useEffect, useState } from "react";
import { addSchedule, ApiError, getRefs } from "../api";
import type { RepoPlatform, Task, TaskRun } from "../types";
import { DAYS, hourLabel } from "./Schedules";

interface Props {
  tasks: Task[];
  platforms: RepoPlatform[];
  ready: boolean;
  onRun: (run: TaskRun) => void;
  onScheduled: () => void;
}

export function Tools({ tasks, platforms, ready, onRun, onScheduled }: Props) {
  const [open, setOpen] = useState<Task | null>(null);
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [refs, setRefs] = useState<string[]>([]);

  const [weekday, setWeekday] = useState(0);
  const [hour, setHour] = useState(10);
  const [scheduleError, setScheduleError] = useState<string | null>(null);

  const wrongCount = !!open?.single_platform && platforms.length !== 1;
  const needsRefs = !!open?.fields.some((f) => f.kind === "ref");
  const refPlatform = needsRefs && !wrongCount && ready ? platforms[0] : null;

  useEffect(() => {
    setRefs([]);
    if (!refPlatform) return;
    let current = true;
    getRefs(refPlatform)
      .then((r) => current && setRefs(r))
      .catch(() => undefined); // only suggestions: names can still be typed
    return () => {
      current = false;
    };
  }, [refPlatform]);

  if (!open) {
    return (
      <div className="tools">
        {tasks.map((t) => (
          <button key={t.id} type="button" className="tool" onClick={() => { setOpen(t); setInputs({}); setScheduleError(null); }}>
            <strong>{t.title}</strong>
            <span>{t.description}</span>
          </button>
        ))}
      </div>
    );
  }

  const complete = open.fields.every((f) => !f.required || inputs[f.name]?.trim());

  function submit(e: FormEvent) {
    e.preventDefault();
    if (open && complete && ready && !wrongCount) onRun({ id: open.id, title: open.title, inputs });
  }

  function schedule() {
    if (!open) return;
    addSchedule({ task: open.id, inputs, platforms, weekday, hour })
      .then(() => {
        setOpen(null);
        onScheduled();
      })
      .catch((e: ApiError) => setScheduleError(e.message));
  }

  return (
    <form className="tool-form" onSubmit={submit}>
      <h3>{open.title}</h3>
      <p>{open.description}</p>
      {open.fields.map((f, i) => {
        const props = {
          id: `field-${f.name}`,
          value: inputs[f.name] ?? "",
          placeholder: f.placeholder,
          maxLength: 20000,
          autoFocus: i === 0,
          onChange: (e: { target: { value: string } }) => {
            const { value } = e.target;
            setInputs((all) => ({ ...all, [f.name]: value }));
          },
        };
        return (
          <label key={f.name} htmlFor={props.id}>
            {f.label}{f.required ? "" : " (optional)"}
            {f.multiline ? <textarea rows={6} {...props} /> : <input type="text" autoComplete="off" list={f.kind === "ref" ? "refs" : undefined} {...props} />}
          </label>
        );
      })}
      {needsRefs && <datalist id="refs">{refs.map((r) => <option key={r} value={r} />)}</datalist>}
      {wrongCount && <p className="hint">Select exactly one platform at the top. Each project has its own versions.</p>}
      <div className="tool-actions">
        <button type="button" className="ghost" onClick={() => setOpen(null)}>Back</button>
        <button type="submit" className="send" disabled={!complete || !ready || wrongCount}>Run</button>
      </div>
      {open.schedulable && (
        <div className="tool-weekly">
          <span>Or every week, showing what changed:</span>
          <select aria-label="Day" value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
            {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
          </select>
          <select aria-label="Time" value={hour} onChange={(e) => setHour(Number(e.target.value))}>
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hourLabel(h)}</option>)}
          </select>
          <button type="button" className="ghost" disabled={!complete || !ready} onClick={schedule}>Schedule</button>
          {scheduleError && <p className="hint" role="alert">{scheduleError}</p>}
        </div>
      )}
    </form>
  );
}
