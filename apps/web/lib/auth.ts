// Dang nhap OIDC (Keycloak) bang Authorization Code + PKCE, khong dung thu vien ngoai.
// Chi chay phia trinh duyet. Token luu sessionStorage (mat khi dong tab) - phu hop MVP/dev.

import { codeText, t } from "./i18n";

type PublicConfig = {
  apiUrl: string;
  keycloakUrl: string;
  realm: string;
  clientId: string;
  /** "local": built-in accounts with a password form. "oidc": redirect to Keycloak. */
  authMode: "local" | "oidc";
  demoMode?: boolean;
};

declare global {
  interface Window {
    aiopsPublicConfig?: Partial<PublicConfig>;
  }
}

const buildConfig: PublicConfig = {
  apiUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
  keycloakUrl: process.env.NEXT_PUBLIC_KEYCLOAK_URL ?? "http://localhost:8080",
  realm: process.env.NEXT_PUBLIC_KEYCLOAK_REALM ?? "aiops",
  clientId: process.env.NEXT_PUBLIC_KEYCLOAK_CLIENT_ID ?? "aiops-web",
  authMode: "oidc",
};

function publicConfig(): PublicConfig {
  return { ...buildConfig, ...(typeof window === "undefined" ? undefined : window.aiopsPublicConfig) };
}

const SAME_ORIGIN = "same-origin";

function apiBase(): string {
  const value = publicConfig().apiUrl;
  return value === SAME_ORIGIN ? "" : publicBase(value);
}

export function demoMode(): boolean {
  return publicConfig().demoMode === true;
}

export function authMode(): "local" | "oidc" {
  return publicConfig().authMode === "local" ? "local" : "oidc";
}

function publicBase(value: string): string {
  const url = new URL(value);
  if (!["https:", "http:"].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
    throw new Error("Invalid public endpoint in AIOps configuration.");
  }
  return url.href.replace(/\/+$/, "");
}

function oidcConfig() {
  const { keycloakUrl, realm, clientId } = publicConfig();
  const endpoint = `${publicBase(keycloakUrl)}/realms/${encodeURIComponent(realm)}/protocol/openid-connect`;
  return { endpoint, clientId };
}

const K = {
  verifier: "pkce_verifier",
  state: "oidc_state",
  access: "access_token",
  id: "id_token",
  exp: "token_exp",
  config: "aiops_session_config",
  returnTo: "aiops_return_to",
};

function configurationKey(): string {
  const { apiUrl, keycloakUrl, realm, clientId } = publicConfig();
  return JSON.stringify([apiUrl, keycloakUrl, realm, clientId]);
}

function sameSessionConfig(): boolean {
  const previous = sessionStorage.getItem(K.config);
  if (previous !== null) return previous === configurationKey();
  const runtime = typeof window === "undefined" ? undefined : window.aiopsPublicConfig;
  return !runtime || Object.keys(runtime).length === 0;
}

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

function saveSession(token: string, expiresIn: number): void {
  sessionStorage.setItem(K.config, configurationKey());
  sessionStorage.setItem(K.access, token);
  sessionStorage.setItem(K.exp, String(Date.now() + expiresIn * 1000));
}

async function passwordRequest(path: string, body: unknown): Promise<{ mustChange: boolean }> {
  const response = await apiFetch(path, "POST", body);
  if (response.status !== 200) throw new Error(errorText(response.status, response.body));
  const session = response.body as { access_token: string; expires_in: number; must_change: boolean };
  saveSession(session.access_token, session.expires_in);
  return { mustChange: session.must_change };
}

export function passwordLogin(username: string, password: string) {
  clearSession();
  return passwordRequest("/api/auth/login", { username, password });
}

export function changePassword(currentPassword: string, newPassword: string) {
  return passwordRequest("/api/auth/password", { current_password: currentPassword, new_password: newPassword });
}

/** Where to go after the identity provider returns. Only paths on this site are accepted. */
export function takeReturnPath(): string {
  const path = sessionStorage.getItem(K.returnTo) ?? "";
  sessionStorage.removeItem(K.returnTo);
  return /^\/(?![/\\])/.test(path) && !path.startsWith("/callback") ? path : "/now";
}

export async function startLogin(): Promise<void> {
  sessionStorage.setItem(K.returnTo, window.location.pathname + window.location.search + window.location.hash);
  const { endpoint, clientId } = oidcConfig();
  const verifier = randomString(64);
  const state = randomString(16);
  const challenge = b64url(
    await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)),
  );
  sessionStorage.setItem(K.config, configurationKey());
  sessionStorage.setItem(K.verifier, verifier);
  sessionStorage.setItem(K.state, state);

  const params = new URLSearchParams({
    client_id: clientId,
    response_type: "code",
    scope: "openid profile email",
    redirect_uri: redirectUri(),
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  });
  window.location.href = `${endpoint}/auth?${params}`;
}

export async function handleCallback(): Promise<void> {
  const q = new URLSearchParams(window.location.search);
  const error = q.get("error");
  if (error) throw new Error(q.get("error_description") ?? error);

  const code = q.get("code");
  const state = q.get("state");
  const savedState = sessionStorage.getItem(K.state);
  const verifier = sessionStorage.getItem(K.verifier);
  if (!code || !state || state !== savedState || !verifier || !sameSessionConfig()) {
    throw new Error(t("The sign-in session expired or could not be verified. Please sign in again."));
  }

  const { endpoint, clientId } = oidcConfig();
  const res = await fetch(`${endpoint}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: clientId,
      code,
      redirect_uri: redirectUri(),
      code_verifier: verifier,
    }),
  });
  if (!res.ok) throw new Error(t("Could not complete sign-in (HTTP {status}).", { status: res.status }));
  const tok = await res.json();

  sessionStorage.removeItem(K.verifier);
  sessionStorage.removeItem(K.state);
  sessionStorage.setItem(K.config, configurationKey());
  sessionStorage.setItem(K.access, tok.access_token);
  sessionStorage.setItem(K.id, tok.id_token ?? "");
  sessionStorage.setItem(K.exp, String(Date.now() + tok.expires_in * 1000));
}

export function getAccessToken(): string | null {
  const t = sessionStorage.getItem(K.access);
  const exp = Number(sessionStorage.getItem(K.exp) ?? 0);
  if (!t) return null;
  if (!sameSessionConfig()) {
    clearSession();
    return null;
  }
  if (Date.now() >= exp) {
    // An in-flight PKCE exchange belongs to a separate lifecycle.
    [K.access, K.id, K.exp].forEach((k) => sessionStorage.removeItem(k));
    return null;
  }
  return t;
}

function clearSession(): void {
  [K.access, K.id, K.exp, K.verifier, K.state, K.config].forEach((k) => sessionStorage.removeItem(k));
}

export function logout(): void {
  if (authMode() === "local") {
    clearSession();
    window.location.href = "/";
    return;
  }
  const { endpoint, clientId } = oidcConfig();
  const idToken = sameSessionConfig() ? sessionStorage.getItem(K.id) : null;
  clearSession();
  const params = new URLSearchParams({
    post_logout_redirect_uri: `${window.location.origin}/`,
    client_id: clientId,
  });
  if (idToken) params.set("id_token_hint", idToken);
  window.location.href = `${endpoint}/logout?${params}`;
}

export async function apiFetch(
  path: string,
  method: "GET" | "POST" = "GET",
  body?: unknown,
): Promise<{ status: number; body: unknown }> {
  const token = getAccessToken();
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(`${apiBase()}${path}`, {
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
  return fetch(`${apiBase()}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

/** A readable message from an API error (FastAPI: {detail: string | {code, message, reasons}}). */
export function errorText(status: number, body: unknown): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string" && d.trim()) return `HTTP ${status}: ${d}`;
  if (Array.isArray(d)) return `HTTP ${status}: ${t("Invalid request data")}`;
  if (d && typeof d === "object") {
    const { code, message, reasons } = d as Record<string, unknown>;
    const known = typeof code === "string" ? codeText(code) : null;
    const details = [
      known ?? (typeof message === "string" ? message.trim() : ""),
      ...(Array.isArray(reasons) ? reasons.filter((reason): reason is string => typeof reason === "string") : []),
    ].filter(Boolean);
    if (known) return `${details.join(" · ")} (${code})`;
    const label = typeof code === "string" && code ? ` ${code}` : "";
    return `HTTP ${status}${label}${details.length ? `: ${details.join(" · ")}` : ""}`;
  }
  return `HTTP ${status}`;
}

export async function getJson<T>(path: string): Promise<T> {
  const response = await apiFetch(path);
  if (response.status !== 200) throw new Error(errorText(response.status, response.body));
  return response.body as T;
}

export async function postJson<T>(path: string, body: unknown = {}): Promise<T> {
  const response = await apiFetch(path, "POST", body);
  if (response.status < 200 || response.status > 299) throw new Error(errorText(response.status, response.body));
  return response.body as T;
}
