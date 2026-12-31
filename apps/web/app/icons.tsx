/** One set of drawings: 20 by 20, one line weight, the colour of the text next to them. */
const PATHS: Record<string, string> = {
  overview: "M3 10.5 10 4l7 6.5M5 9v7h10V9", incidents: "M10 3.5 17.5 16h-15zM10 8.5v3.5M10 14.2v.1", approvals: "M4 10.5l4 4 8-9", chat: "M3.5 4.5h13v9H9l-3.5 3v-3h-2z",
  settings: "M3 6h8M15 6h2M3 14h2M9 14h8M13 4v4M7 12v4", search: "M9 3.5a5.5 5.5 0 1 1 0 11 5.5 5.5 0 0 1 0-11M13 13l4 4", system: "M3 4.5h14v9H3zM7 16.5h6", light: "M10 6.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7M10 2v1.5M10 16.5V18M2 10h1.5M16.5 10H18M4.5 4.5l1 1M14.5 14.5l1 1M4.5 15.5l1-1M14.5 5.5l1-1", dark: "M16 12.5A6.8 6.8 0 0 1 7.5 4a6.8 6.8 0 1 0 8.5 8.5",
  notify: "M5.5 13.500V9a4.5 4.5 0 0 1 9 0v4.500M3.5 13.500h13M8.5 16.200h3", metrics: "M3 16.500h14M5 13l3.5-4 3 2.500L16 5.5", logs: "M4 5h12M4 8.5h8M4 12h12M4 15.500h6", traces: "M3.5 5h7M7 10h7M10.5 15h6", ai: "M10 3l1.8 5.200L17 10l-5.2 1.800L10 17l-1.8-5.200L3 10l5.2-1.800z",
  cloud: "M6 15.500a3.5 3.5 0 0 1-.3-7A4.8 4.8 0 0 1 15 9.500a3 3 0 0 1-.3 6z", receive: "M10 3.500v9M6.5 9.500l3.5 3.5 3.5-3.500M3.5 16.500h13", people: "M7.5 4a2.8 2.8 0 1 1 0 5.6 2.8 2.8 0 0 1 0-5.600M2.5 16.500c0-3 2.2-4.7 5-4.700s5 1.7 5 4.700M13 4.500a2.5 2.5 0 0 1 0 4.800M14.5 12c1.9.5 3 2.1 3 4.5", copy: "M7 7h9.500v9.500H7zM13 7V3.500H3.500V13H7", close: "M5 5l10 10M15 5L5 15",
};
export function Icon({ name }: { name: string }) {
  return <svg className="icon" viewBox="0 0 20 20" aria-hidden="true"><path d={PATHS[name] ?? ""} /></svg>;
}
