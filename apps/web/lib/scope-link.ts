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

type Place = { cluster_id: string; namespace: string };

/** Where a page starts: the worst service comes first in the list, and an empty namespace only when nothing runs anywhere. */
export function startScope(clusters: Parameters<typeof visibleScope>[1], services: readonly Place[], only?: string): Scope {
  const known = clusters.filter(c => !only || c.id === only);
  const busy = services.find(s => known.some(c => c.id === s.cluster_id && c.namespaces.includes(s.namespace)));
  return busy ? { cluster: busy.cluster_id, namespace: busy.namespace } : { cluster: known[0]?.id ?? "", namespace: known[0]?.namespaces[0] ?? "" };
}
