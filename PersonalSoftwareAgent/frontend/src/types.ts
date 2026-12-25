export type RepoPlatform = "ios" | "android" | "web" | "msite";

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
}

export interface HealthResponse {
  status: "ok" | "degraded";
  repo: RepoState;
  repos: { ios: RepoState; android: RepoState; web?: RepoState; msite?: RepoState };
  search: { engine: string; available: boolean; version: string | null };
  answer_provider: string;
}

export interface Message {
  id: number;
  role: "user" | "agent";
  text: string;
  response?: ChatResponse;
  error?: string;
}

export interface Conversation {
  id: string;
  title: string;
  platforms: RepoPlatform[];
  sessionId: string | null;
  updatedAt: number;
  messages: Message[];
}
