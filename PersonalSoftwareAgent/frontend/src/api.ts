import type { ChatResponse, HealthResponse, RepoPlatform } from "./types";

export class ApiError extends Error {
  constructor(message: string, public code: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError("Cannot reach the backend. Is it running on 127.0.0.1:8000?", "network");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const err = body?.error;
    throw new ApiError(err?.message ?? `Request failed (${res.status})`, err?.code ?? "http");
  }
  return body as T;
}

export const getHealth = () => request<HealthResponse>("/api/health");

export const askQuestion = (question: string, sessionId: string | null, platforms: RepoPlatform[]) =>
  request<ChatResponse>("/api/chat", {
    method: "POST",
    body: JSON.stringify({ question, session_id: sessionId, platforms }),
  });
