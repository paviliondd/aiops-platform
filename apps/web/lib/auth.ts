// Dang nhap OIDC (Keycloak) bang Authorization Code + PKCE, khong dung thu vien ngoai.
// Chi chay phia trinh duyet. Token luu sessionStorage (mat khi dong tab) - phu hop MVP/dev.

export const KEYCLOAK_URL = process.env.NEXT_PUBLIC_KEYCLOAK_URL ?? "http://localhost:8080";
export const REALM = process.env.NEXT_PUBLIC_KEYCLOAK_REALM ?? "aiops";
export const CLIENT_ID = process.env.NEXT_PUBLIC_KEYCLOAK_CLIENT_ID ?? "aiops-web";
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const OIDC = `${KEYCLOAK_URL}/realms/${REALM}/protocol/openid-connect`;

const K = {
  verifier: "pkce_verifier",
  state: "oidc_state",
  access: "access_token",
  id: "id_token",
  exp: "token_exp",
};

function redirectUri(): string {
  return `${window.location.origin}/callback`;
}

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  arr.forEach((b) => (s += String.fromCharCode(b)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomString(bytes = 32): string {
  return b64url(crypto.getRandomValues(new Uint8Array(bytes)));
}

export async function startLogin(): Promise<void> {
  const verifier = randomString(64);
  const state = randomString(16);
  const challenge = b64url(
    await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)),
  );
  sessionStorage.setItem(K.verifier, verifier);
  sessionStorage.setItem(K.state, state);

  const params = new URLSearchParams({
    client_id: CLIENT_ID,
    response_type: "code",
    scope: "openid profile email",
    redirect_uri: redirectUri(),
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  window.location.href = `${OIDC}/auth?${params}`;
}

export async function handleCallback(): Promise<void> {
  const q = new URLSearchParams(window.location.search);
  const error = q.get("error");
  if (error) throw new Error(q.get("error_description") ?? error);

  const code = q.get("code");
  const state = q.get("state");
  const savedState = sessionStorage.getItem(K.state);
  const verifier = sessionStorage.getItem(K.verifier);
  if (!code || !state || state !== savedState || !verifier) {
    throw new Error("Phien dang nhap khong hop le (state/verifier). Hay dang nhap lai.");
  }

  const res = await fetch(`${OIDC}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: CLIENT_ID,
      code,
      redirect_uri: redirectUri(),
      code_verifier: verifier,
    }),
  });
  if (!res.ok) throw new Error(`Doi code lay token that bai (${res.status})`);
  const tok = await res.json();

  sessionStorage.removeItem(K.verifier);
  sessionStorage.removeItem(K.state);
  sessionStorage.setItem(K.access, tok.access_token);
  sessionStorage.setItem(K.id, tok.id_token ?? "");
  sessionStorage.setItem(K.exp, String(Date.now() + tok.expires_in * 1000));
}

export function getAccessToken(): string | null {
  const t = sessionStorage.getItem(K.access);
  const exp = Number(sessionStorage.getItem(K.exp) ?? 0);
  if (!t) return null;
  if (Date.now() >= exp) {
    // An in-flight PKCE exchange belongs to a separate lifecycle.
    [K.access, K.id, K.exp].forEach((k) => sessionStorage.removeItem(k));
    return null;
  }
  return t;
}

function clearSession(): void {
  [K.access, K.id, K.exp, K.verifier, K.state].forEach((k) => sessionStorage.removeItem(k));
}

export function logout(): void {
  const idToken = sessionStorage.getItem(K.id);
  clearSession();
  const params = new URLSearchParams({
    post_logout_redirect_uri: `${window.location.origin}/`,
    client_id: CLIENT_ID,
  });
  if (idToken) params.set("id_token_hint", idToken);
  window.location.href = `${OIDC}/logout?${params}`;
}

export async function apiFetch(
  path: string,
  method: "GET" | "POST" = "GET",
  body?: unknown,
): Promise<{ status: number; body: unknown }> {
  const token = getAccessToken();
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    /* khong co body */
  }
  return { status: res.status, body: json };
}

/** Authenticated raw response for downloads and other non-JSON API bodies. */
export async function apiRequest(
  path: string,
  method: "GET" | "POST" = "GET",
  body?: unknown,
): Promise<Response> {
  const token = getAccessToken();
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  return fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/** Rut thong bao loi de doc tu phan hoi cua API (FastAPI: {detail: string | {code,message,reasons}}). */
export function errorText(status: number, body: unknown): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return `HTTP ${status}: ${d}`;
  if (d && typeof d === "object") {
    const o = d as { code?: string; message?: string; reasons?: string[] };
    const reasons = o.reasons?.length ? ` [${o.reasons.join(", ")}]` : "";
    return `HTTP ${status}${o.code ? ` ${o.code}` : ""}: ${o.message ?? ""}${reasons}`;
  }
  if (Array.isArray(d)) return `HTTP ${status}: du lieu gui len khong hop le`;
  return `HTTP ${status}`;
}
