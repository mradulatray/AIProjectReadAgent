export async function login(email: string, password: string) {
  return fetch("/api/login", { method: "POST", body: JSON.stringify({ email, password }) });
}
