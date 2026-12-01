import { useEffect, useState } from "react";
import { Link } from "react-router";

import { usePageTitle } from "../a11y";
import { moderation, type AuditEvent } from "../api";
import { formatDate } from "../listings/dates";
import { ACTION_LABELS } from "../moderation/text";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: AuditEvent[] };

function Target({ event }: { event: AuditEvent }) {
  if (event.target_type === "listing") return <Link to={`/listings/${event.target_id}`}>Listing</Link>;
  if (event.target_type === "claim") return <Link to={`/claims/${event.target_id}`}>Claim</Link>;
  return <span>Account {event.target_id.slice(0, 8)}</span>;
}

function summary(details: Record<string, unknown>): string {
  const parts: string[] = [];
  if (details.from && details.to) parts.push(`${String(details.from).replace("_", " ")} → ${String(details.to).replace("_", " ")}`);
  if (typeof details.reports === "number" && details.reports) parts.push(`${details.reports} report${details.reports === 1 ? "" : "s"} closed`);
  if (details.role) parts.push(`as ${String(details.role)}`);
  if (details.note) parts.push(`“${String(details.note)}”`);
  return parts.join(" · ");
}

/** FR-024: who did what, newest first. Moderators only. */
export default function AuditTrail() {
  usePageTitle("Audit trail");
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    moderation
      .audit(undefined, controller.signal)
      .then(({ items }) => setState({ status: "ready", items }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="card wide moderation">
      <div className="title-row">
        <h1>Audit trail</h1>
        <Link to="/moderation">Back to reports</Link>
      </div>
      <p className="hint">The latest 100 security and moderation actions. Claim text is never recorded.</p>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load the audit trail. Check your connection and try again.
        </p>
      )}
      {state.status === "ready" && state.items.length === 0 && <p>Nothing recorded yet.</p>}
      {state.status === "ready" && state.items.length > 0 && (
        <div className="table-scroll">
          <table className="audit">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Who</th>
                <th scope="col">What</th>
                <th scope="col">On</th>
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {state.items.map((e) => (
                <tr key={e.id}>
                  <td>{formatDate(e.created_at)}</td>
                  <td>{e.actor}</td>
                  <td>{ACTION_LABELS[e.action] ?? e.action}</td>
                  <td>
                    <Target event={e} />
                  </td>
                  <td>{summary(e.details)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
