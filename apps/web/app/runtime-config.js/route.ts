export const dynamic = "force-dynamic";

function publicEndpoint(value: string | undefined): string | undefined {
  if (value === undefined) return undefined;
  try {
    const url = new URL(value);
    if (["http:", "https:"].includes(url.protocol) && !url.username && !url.password && !url.search && !url.hash) {
      return value;
    }
  } catch {
    // Keep an invalid override invalid without returning its contents.
  }
  return "";
}

export function GET() {
  const config = {
    // Without a public API address, the browser calls this site and app/api forwards to the API service.
    apiUrl: publicEndpoint(process.env.AIOPS_PUBLIC_API_URL) ?? (process.env.AIOPS_API_INTERNAL_URL ? "same-origin" : undefined),
    authMode: process.env.AIOPS_AUTH_MODE === "local" ? "local" : "oidc",
    demoMode: process.env.AIOPS_DEMO_MODE === "true" || undefined,
    keycloakUrl: publicEndpoint(process.env.AIOPS_PUBLIC_KEYCLOAK_URL),
    realm: process.env.AIOPS_PUBLIC_KEYCLOAK_REALM,
    clientId: process.env.AIOPS_PUBLIC_KEYCLOAK_CLIENT_ID,
  };
  return new Response(`window.aiopsPublicConfig = Object.freeze(${JSON.stringify(config)});\n`, {
    headers: {
      "Content-Type": "application/javascript; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
