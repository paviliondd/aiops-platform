"use client";
import { ago, t, when } from "../lib/i18n";
import { describe, lookText, reached, reasonsText, STAGES, type Sample, type Stage, type Story, type StoryChange } from "../lib/story";

/** Where one incident stands. In lists the line alone tells it; the words are there for screen readers and phones. */
export function Track({ stage }: { stage: Stage }) {
  const at = reached(stage);
  return <span className="track" role="img" aria-label={stage === "done" ? t("All four stages are done") : t("Now at: {stage}", { stage: t(`stage:${STAGES[at]}`) })}>
    {STAGES.map((name, i) => <i key={name} className={i < at ? "past" : i === at ? "now" : ""} />)}
    <b aria-hidden="true">{stage === "done" ? t("Done") : t(`stage:${STAGES[at]}`)}</b>
  </span>;
}

const MARK = { suspect: "▲", clear: "✓", no_data: "–" } as const;
/** Five checks that need no AI: which source points at the cause, which one is clean, which one has nothing to say. */
function Looks({ story }: { story: Story }) {
  return <ul className="looks">{story.looks.map(l => <li key={l.look} className={`look-${l.result}`} title={lookText(l)}>
    <span aria-hidden="true">{MARK[l.result]}</span> {t(`look-name:${l.look}`)}<span className="ui-hidden">: {t(`look-result:${l.result}`)}</span></li>)}</ul>;
}

/** One mark per minute after a change. Empty places are minutes still to come. */
export function Watch({ samples, over }: { samples: Sample[]; over: boolean }) {
  const places = Math.max(10, samples.length);
  return <span className="watch" role="img" aria-label={t("{n} checks so far, {ok} healthy", { n: samples.length, ok: samples.filter(s => s.state === "healthy").length })}>
    {Array.from({ length: places }, (_, i) => { const s = samples[i];
      return s ? <i key={i} className={s.state} title={`${when(s.at)}: ${t(`sample:${s.state}`)}${s.reasons.length ? ` (${reasonsText(s.reasons)})` : ""}`} /> : over ? null : <i key={i} />; })}</span>;
}

function Resolve({ change, resolved }: { change: StoryChange | null; resolved: boolean }) {
  if (!change) return <p>{resolved ? t("Fixed outside AIOps.") : t("No change requested yet.")}</p>;
  return <><p>{change.action ? describe(change.action) : t("Approved change")}</p>
    <p className="quiet">{change.state === "pending" ? t("{n} of {all} approvals", { n: change.approvals, all: change.required_approvals }) : t(`change-state:${change.state}`)}{" "}
      <a href={`/approvals#${change.approval_id}`}>{change.state === "pending" ? t("Review it") : t("Open the request")}</a></p></>;
}

function Validate({ story, resolved }: { story: Story; resolved: boolean }) {
  const { change } = story;
  if (!change || !["watching", "healthy", "degraded", "unknown", "rolled_back"].includes(change.state)) return <p>{resolved ? t("The workload stayed healthy.") : story.stage === "validate" ? t("No failure seen any more. It closes once that lasts.") : t("Starts after a change: ten minutes, one check each minute.")}</p>;
  const last = change.watch[change.watch.length - 1];
  return <><Watch samples={change.watch} over={change.state !== "watching"} />
    <p>{change.state === "watching" ? t("Minute {n} of 10", { n: Math.min(10, change.watch.length) }) : t(`verdict:${change.state}`)}</p>
    <p className="quiet">{change.rollback && change.rollback.state !== "succeeded" ? t(`undo:${change.rollback.state}`) : change.state === "watching" ? (last?.reasons.length ? reasonsText(last.reasons) : change.auto_rollback ? t("Undone automatically if it does not hold.") : t("It is not undone automatically."))
      : change.recovery?.basis === "workload" && change.state === "healthy" ? t("Judged by the pods. No metrics are connected.") : reasonsText(change.recovery?.reasons ?? [])}</p></>;
}

/** The whole incident on one line: found, explained, fixed, checked. */
export function StoryTrack({ story, since, signals, onOpen }: { story: Story; since: string; signals: string[]; onOpen: (id: string) => void }) {
  const at = reached(story.stage), resolved = story.stage === "done", { origin, affected } = story.related;
  const body = [
    <><p>{signals.join(", ")}</p><p className="quiet"><time dateTime={since} title={when(since)}>{ago(since)}</time></p>
      {origin && <p>{t("Follows from")} <button className="ui-link" onClick={() => onOpen(origin.id)}>{origin.name}</button></p>}
      {affected.length > 0 && <details><summary>{t("{n} more affected", { n: affected.length })}</summary>{affected.map(a => <button key={a.id} className="ui-link" onClick={() => onOpen(a.id)}>{a.name}</button>)}</details>}</>,
    <Looks key="looks" story={story} />,
    <Resolve key="resolve" change={story.change} resolved={resolved} />,
    <Validate key="validate" story={story} resolved={resolved} />,
  ];
  return <ol className="story" aria-label={t("Progress")}>{STAGES.map((name, i) => <li key={name} className={i < at ? "past" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
    <h3>{t(`stage:${name}`)}</h3>{body[i]}</li>)}</ol>;
}
