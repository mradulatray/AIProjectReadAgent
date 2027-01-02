import { useEffect, useState } from "react";
import { ApiError, deleteSchedule, getSchedules, runSchedule } from "../api";
import type { RepoPlatform, Schedule } from "../types";

export const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const hourLabel = (hour: number) => `${String(hour).padStart(2, "0")}:00`;
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

interface Props {
  labels: Record<RepoPlatform, string>;
  version: number; // changes when a report was added
  onOpen: (schedule: Schedule, changesOnly: boolean) => void;
}

export function Schedules({ labels, version, onOpen }: Props) {
  const [list, setList] = useState<Schedule[]>([]);
  const [error, setError] = useState<string | null>(null);
  // Other devices may not see the reports, so the list simply stays empty there.
  const load = () => getSchedules().then(setList).catch(() => undefined);

  useEffect(() => {
    void load();
    const timer = setInterval(load, 10_000);
    return () => clearInterval(timer);
  }, [version]);

  const act = (action: Promise<unknown>) =>
    action.then(() => setError(null)).catch((e: ApiError) => setError(e.message)).then(load);

  if (list.length === 0) return null;
  return (
    <>
      <h2 className="tools-title">Weekly reports</h2>
      <p>They run while the agent is running. A missed report runs at the next start.</p>
      {error && <p className="hint" role="alert">{error}</p>}
      <div className="schedules">
        {list.map((s) => (
          <div key={s.id} className="schedule">
            <strong>{s.title}: {Object.values(s.inputs).filter(Boolean).join(", ")}</strong>
            <span>
              {s.platforms.map((p) => labels[p]).join(", ")} · {DAYS[s.weekday]} {hourLabel(s.hour)}
              {s.running ? " · Running now…" : ` · Next: ${when(s.next_run)}`}
              {s.last_run && ` · Last: ${when(s.last_run)}`}
            </span>
            {s.error && <span className="schedule-error">The last run failed: {s.error}</span>}
            <div className="tool-actions">
              {s.changes && <button type="button" className="ghost" onClick={() => onOpen(s, true)}>What changed</button>}
              {s.response && <button type="button" className="ghost" onClick={() => onOpen(s, false)}>Full report</button>}
              <button type="button" className="ghost" disabled={s.running} onClick={() => void act(runSchedule(s.id))}>Run now</button>
              <button
                type="button"
                className="ghost"
                onClick={() => window.confirm("Delete this weekly report and its last result?") && void act(deleteSchedule(s.id))}
              >
                Delete
              </button>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
