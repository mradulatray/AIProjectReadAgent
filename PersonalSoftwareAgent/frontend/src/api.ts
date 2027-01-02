import type { ChatResponse, HealthResponse, Mode, RepoPlatform, Schedule, Task } from "./types";

export class ApiError extends Error {
  constructor(message: string, public code: string) {
    super(message);
  }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch (e) {
    if (init?.signal?.aborted) throw e;
    throw new ApiError("Cannot reach the backend. Is it running on 127.0.0.1:8000?", "network");
  }
  if (res.status === 401) window.location.assign("/login"); // only other devices need to log in
  if (!res.ok) {
    const err = (await res.json().catch(() => null))?.error;
    throw new ApiError(err?.message ?? `Request failed (${res.status})`, err?.code ?? "http");
  }
  return res;
}

const get = async <T>(path: string) => (await (await send(path)).json()) as T;

export const getHealth = () => get<HealthResponse>("/api/health");
export const getTasks = async () => (await get<{ tasks: Task[] }>("/api/tasks")).tasks;
export const getRefs = async (p: RepoPlatform) => (await get<{ refs: string[] }>(`/api/refs?platform=${p}`)).refs;

export interface Voice { name: string; lang: string }
/** Voices of the Mac that runs the backend, the default one first. */
export type Language = "en" | "hi";
export const getVoices = async (language: Language) => (await get<{ voices: Voice[] }>(`/api/voices?language=${language}`)).voices;
export const getSpeech = async (text: string, voice: string, speed: number, language: Language, signal: AbortSignal) =>
  (await send("/api/speak", { method: "POST", body: JSON.stringify({ text, voice, speed, language }), signal })).arrayBuffer();

const post = (path: string, body: unknown = {}) => send(path, { method: "POST", body: JSON.stringify(body) });
export const getSchedules = async () => (await get<{ schedules: Schedule[] }>("/api/schedules")).schedules;
export const addSchedule = (s: Pick<Schedule, "task" | "inputs" | "platforms" | "weekday" | "hour">) => post("/api/schedules", s);
export const runSchedule = (id: string) => post(`/api/schedules/${id}/run`);
export const deleteSchedule = (id: string) => post(`/api/schedules/${id}/delete`);

export const openFile = (platform: RepoPlatform, path: string, line: number) =>
  send("/api/open", { method: "POST", body: JSON.stringify({ platform, path, line }) });

export interface AskBody {
  question?: string;
  task?: string;
  inputs?: Record<string, string>;
  previous_report?: string;
  spoken?: boolean; // the answer will be read aloud
  language?: Language; // of a spoken answer
  images?: string[]; // screenshots, base64
  session_id: string | null;
  platforms: RepoPlatform[];
  mode: Mode;
}

interface AskEvents {
  onProgress: (text: string) => void;
  onDraft: (text: string) => void; // the whole answer so far; empty when it starts over
}

// Reads the answer as one JSON object per line: progress and parts of the answer, then `done` or `error`.
export async function ask(body: AskBody, { onProgress, onDraft }: AskEvents, signal: AbortSignal): Promise<ChatResponse> {
  const res = await send("/api/chat/stream", { method: "POST", body: JSON.stringify(body), signal });
  const reader = res.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let draft = "";
  for (;;) {
    const { done, value } = await reader.read().catch((e) => {
      if (signal.aborted) throw e;
      throw new ApiError("The connection to the backend was lost before the answer arrived.", "network");
    });
    if (done) throw new ApiError("The backend stopped before the answer was ready.", "network");
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop()!;
    for (const line of lines) {
      const event = JSON.parse(line);
      if (event.type === "progress") onProgress(event.text);
      else if (event.type === "delta") onDraft((draft += event.text));
      else if (event.type === "reset") onDraft((draft = ""));
      else if (event.type === "error") throw new ApiError(event.message, event.code);
      else return event.response;
    }
  }
}
