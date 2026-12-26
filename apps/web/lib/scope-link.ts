import { t } from "./i18n";

export type Scope = { cluster: string; namespace: string };

export function explorerHref(scope: Scope, uid?: string) {
  const query = new URLSearchParams(scope);
  if (uid) query.set("uid", uid);
  return `/explorer?${query}`;
}

export function visibleScope(
  search: string,
  clusters: readonly { id: string; namespaces: readonly string[] }[],
) {
  const query = new URLSearchParams(search);
  const cluster = query.get("cluster");
  const namespace = query.get("namespace");
  if (!cluster || !namespace || !clusters.some(c => c.id === cluster && c.namespaces.includes(namespace))) {
    return null;
  }
  return { cluster, namespace };
}

export function visibleExplorerScope(search: string, clusters: Parameters<typeof visibleScope>[1]) {
  const scope = visibleScope(search, clusters);
  return scope ? { ...scope, uid: new URLSearchParams(search).get("uid") } : null;
}

export function incidentHref(scope: Scope, id?: string) {
  const query = new URLSearchParams(scope);
  return `/incidents?${query}${id ? `#${encodeURIComponent(id)}` : ""}`;
}

export function incidentTarget(
  search: string,
  hash: string,
  clusters: Parameters<typeof visibleScope>[1],
) {
  const scope = visibleScope(search, clusters);
  if (search && !scope) throw new Error(t("The linked cluster or namespace is unavailable to your account."));
  const id = hash.slice(1);
  if (id && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) {
    throw new Error(t("The incident link has an invalid ID."));
  }
  return { scope, id: id.toLowerCase() };
}
