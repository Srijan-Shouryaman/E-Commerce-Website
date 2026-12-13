// Browser client for the cookie flow (REFRESH_COOKIE_ENABLED=true).
// - The access token lives in memory only (never localStorage).
// - The refresh token is an HttpOnly cookie, so JS never sees it.
// - Refreshes are serialized: one in-flight call per tab, one at a time across tabs.

const API = "/api/v1";

let accessToken = null;
let inflight = null;

export async function login(email, password) {
  const res = await fetch(`${API}/auth/login`, {
    method: "POST",
    credentials: "include",
    body: new URLSearchParams({ username: email, password }),
  });
  if (!res.ok) throw new Error("Login failed");
  accessToken = (await res.json()).access_token;
}

export async function logout() {
  await fetch(`${API}/auth/logout`, { method: "POST", credentials: "include" });
  accessToken = null;
}

function refreshAccessToken() {
  // Every caller in this tab shares the same promise; the Web Lock makes other tabs wait their turn.
  // Because the cookie is shared by all tabs, a tab that waits will send the already-rotated token.
  inflight ??= navigator.locks
    .request("auth-refresh", async () => {
      const res = await fetch(`${API}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        accessToken = null;
        throw new Error("Session expired");
      }
      accessToken = (await res.json()).access_token;
    })
    .finally(() => {
      inflight = null;
    });
  return inflight;
}

export async function apiFetch(url, options = {}, canRetry = true) {
  const tokenUsed = accessToken;
  const headers = new Headers(options.headers);
  if (tokenUsed) headers.set("Authorization", `Bearer ${tokenUsed}`);

  const res = await fetch(url, { ...options, headers, credentials: "include" });
  if (res.status !== 401 || !canRetry) return res;

  // Another request may already have refreshed while this one was in flight.
  if (accessToken === tokenUsed) {
    try {
      await refreshAccessToken();
    } catch {
      return res; // session is gone: send the user to the login screen
    }
  }
  return apiFetch(url, options, false);
}