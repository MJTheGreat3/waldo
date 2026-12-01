import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { useFocusOnChange, usePageTitle } from "../a11y";
import { moderation, photoSrc, type QueueItem } from "../api";
import { formError } from "../auth/errors";
import { TextAreaField } from "../components/Field";
import { formatDate } from "../listings/dates";
import { PUBLIC } from "../listings/labels";
import { KindBadge, StatusBadge } from "../listings/StatusBadge";
import { reasonLabel } from "../moderation/text";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: QueueItem[] };

function QueueCard({ item, onDone }: { item: QueueItem; onDone: (message: string, keep?: QueueItem) => void }) {
  const { listing, owner, reports } = item;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const thumb = listing.photos[0];
  const titleId = `queue-${listing.id}`;

  async function run(fn: () => Promise<unknown>, message: string, keep?: QueueItem) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      // Hiding or dismissing takes the card away; a suspension keeps it, usable again.
      if (keep) setNote("");
      onDone(message, keep);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }
  const text = () => note.trim() || undefined;
  const suspended = owner.status === "suspended";

  return (
    <li className="queue-item" aria-labelledby={titleId}>
      {thumb ? (
        <img src={photoSrc(thumb.thumb_url)} alt="" width={96} height={96} loading="lazy" />
      ) : (
        <span className="thumb empty" aria-hidden="true" />
      )}
      <div>
        <p className="badges">
          <KindBadge kind={listing.kind} /> <StatusBadge status={listing.status} />
        </p>
        <h2 id={titleId}>
          <Link to={`/listings/${listing.id}`}>{listing.title}</Link>
        </h2>
        <p className="hint">
          By {owner.display_name}
          {suspended && <span className="badge badge-removed"> Suspended</span>}
        </p>
        <ul className="reports" aria-label={`${reports.length} open report${reports.length === 1 ? "" : "s"}`}>
          {reports.map((r) => (
            <li key={r.id}>
              <strong>{reasonLabel(r.reason)}</strong> · <span className="hint">{formatDate(r.created_at)}</span>
              {r.details && <p className="description">{r.details}</p>}
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="alert">
            {error}
          </p>
        )}
        <TextAreaField
          label="Note for the audit trail (optional)"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          maxLength={500}
          rows={2}
        />
        <div className="actions" role="group" aria-labelledby={titleId}>
          {PUBLIC.has(listing.status) && (
            <button
              type="button"
              className="danger"
              disabled={busy}
              onClick={() => run(() => moderation.act(listing.id, "hide", text()), `Hid “${listing.title}”.`)}
            >
              Hide listing
            </button>
          )}
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => run(() => moderation.dismiss(listing.id, text()), `Dismissed the reports on “${listing.title}”.`)}
          >
            Dismiss reports
          </button>
          {owner.role === "user" && (
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() =>
                run(
                  () => moderation.setUser(owner.id, suspended ? "reinstate" : "suspend", text()),
                  suspended ? `Reinstated ${owner.display_name}.` : `Suspended ${owner.display_name}. Their sessions ended.`,
                  { ...item, owner: { ...owner, status: suspended ? "active" : "suspended" } },
                )
              }
            >
              {suspended ? "Reinstate owner" : "Suspend owner"}
            </button>
          )}
        </div>
      </div>
    </li>
  );
}

/** FR-023: reported listings, the longest waiting first. Moderators only. */
export default function ModerationQueue() {
  usePageTitle("Moderation");
  const [state, setState] = useState<State>({ status: "loading" });
  const [message, setMessage] = useState<string | null>(null);
  const messageRef = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(message, () => messageRef.current);

  useEffect(() => {
    const controller = new AbortController();
    moderation
      .queue(controller.signal)
      .then(({ items }) => setState({ status: "ready", items }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, []);

  function done(id: string, text: string, keep?: QueueItem) {
    setState((s) =>
      s.status === "ready"
        ? { status: "ready", items: keep ? s.items.map((i) => (i.listing.id === id ? keep : i)) : s.items.filter((i) => i.listing.id !== id) }
        : s,
    );
    // A new object each time, so the same text twice still moves focus.
    setMessage(text);
  }

  return (
    <section className="card wide moderation">
      <div className="title-row">
        <h1>Moderation</h1>
        <Link to="/moderation/audit">Audit trail</Link>
      </div>
      {message && (
        <p ref={messageRef} role="status" className="notice">
          {message}
        </p>
      )}
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load the reports. Check your connection and try again.
        </p>
      )}
      {state.status === "ready" && state.items.length === 0 && <p>No open reports. Nothing to review.</p>}
      {state.status === "ready" && state.items.length > 0 && (
        <ul className="queue">
          {state.items.map((item) => (
            <QueueCard
              key={item.listing.id}
              item={item}
              onDone={(text, keep) => done(item.listing.id, text, keep)}
            />
          ))}
        </ul>
      )}
    </section>
  );
}
