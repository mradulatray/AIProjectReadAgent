export interface Citation {
  path: string;
  start_line: number;
  end_line: number;
  terms: string[];
}

export interface ChatResponse {
  status: "answered" | "no_evidence";
  answer: string;
  verified: boolean;
  citations: Citation[];
  terms: string[];
  session_id?: string | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  repo: {
    configured: boolean;
    valid: boolean;
    name: string | null;
    markers: string[];
    error: { code: string; message: string } | null;
  };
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
