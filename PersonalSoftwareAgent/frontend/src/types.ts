export type RepoPlatform = "ios" | "android" | "web" | "msite";
export type Mode = "fast" | "detailed";

export interface RepoState {
  configured: boolean;
  valid: boolean;
  name: string | null;
  markers: string[];
  error: { code: string; message: string } | null;
}

export interface Citation {
  path: string;
  platform?: RepoPlatform;
  start_line: number;
  end_line: number;
  terms: string[];
}

export interface ChatResponse {
  status: "answered" | "no_evidence" | "needs_clarification";
  confidence?: number | null;
  answer: string;
  verified: boolean;
  citations: Citation[];
  terms: string[];
  session_id?: string | null;
  cost_usd?: number | null;
  mode?: Mode;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  repo: RepoState;
  repos: { ios: RepoState; android: RepoState; web?: RepoState; msite?: RepoState };
  search: { engine: string; available: boolean; version: string | null };
  answer_provider: string;
}

export interface TaskField {
  name: string;
  label: string;
  placeholder: string;
  required: boolean;
  multiline: boolean;
  kind: "text" | "ref" | "ticket";
}

export interface Task {
  id: string;
  title: string;
  description: string;
  fields: TaskField[];
  single_platform: boolean;
  schedulable: boolean;
}

export interface TaskRun {
  id: string;
  title: string;
  inputs: Record<string, string>;
}

export interface Message {
  id: number;
  role: "user" | "agent";
  text: string;
  response?: ChatResponse;
  error?: string;
  seconds?: number;
  thumbs?: string[]; // small previews of the attached screenshots
  // Set on the answer of a tool, so it can be run again and compared.
  task?: TaskRun;
}

export interface Schedule {
  id: string;
  task: string;
  title: string;
  inputs: Record<string, string>;
  platforms: RepoPlatform[];
  weekday: number; // Monday is 0
  hour: number;
  next_run: number;
  last_run: number | null;
  error: string | null;
  response: ChatResponse | null;
  changes: string | null;
  running: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  platforms: RepoPlatform[];
  sessionId: string | null;
  updatedAt: number;
  messages: Message[];
  pinned?: boolean;
}
