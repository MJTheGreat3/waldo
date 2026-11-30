import { useEffect, useId, useState } from "react";
import { Link } from "react-router";

import { matches, photoSrc, type Match, type Verdict } from "../api";
import { formError } from "../auth/errors";
import { formatDayRange } from "./dates";
import { categoryLabel, KIND_LABELS } from "./labels";
import { BAND_LABELS, question, reasons, VERDICT_BUTTONS, VERDICT_SAVED } from "./matchText";
import { KindBadge } from "./StatusBadge";

/** One suggestion: the other listing, why it may be the same item, and the owner's verdict. */
export function MatchCard({ match }: { match: Match }) {
  const { other } = match;
  const thumb = other.photos[0];
  const [verdict, setVerdict] = useState<Verdict | null>(match.feedback);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  const questionId = `${id}-question`;
  const titleId = `${id}-title`;

  async function choose(next: Verdict) {
    // aria-disabled rather than disabled while saving: a disabled button loses focus.
    if (busy) return;
    // Pressing the chosen answer again takes it back.
    const clearing = verdict === next;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      if (clearing) await matches.clearFeedback(match.id);
      else await matches.setFeedback(match.id, next);
      setVerdict(clearing ? null : next);
      setMessage(clearing ? "Answer removed." : VERDICT_SAVED[next]);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className={`match${verdict === "not_helpful" ? " dismissed" : ""}`}>
      {thumb ? (
        <img src={photoSrc(thumb.thumb_url)} alt="" loading="lazy" width={400} height={400} />
      ) : (
        <span className="result-image empty" aria-hidden="true" />
      )}
      <div className="match-text">
        <p className="badges">
          <span className={`badge badge-band-${match.band}`}>{BAND_LABELS[match.band]}</span>{" "}
          <KindBadge kind={other.kind} />
        </p>
        <h3 id={titleId}>
          <Link to={`/listings/${other.id}`}>{other.title}</Link>
        </h3>
        <p className="hint">
          {categoryLabel(other.category)} · {other.area} · {KIND_LABELS[other.kind]}{" "}
          {formatDayRange(other.occurred_from, other.occurred_to)}
        </p>
        <ul className="reasons" aria-label="Why it may match">
          {reasons(match.signals).map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
        {/* The title in the group's name tells the cards' identical buttons apart. */}
        <div className="verdict" role="group" aria-labelledby={`${questionId} ${titleId}`}>
          <span id={questionId}>{question(match.listing.kind)}</span>
          {VERDICT_BUTTONS.map((b) => (
            <button
              key={b.verdict}
              type="button"
              className="secondary small"
              aria-pressed={verdict === b.verdict}
              aria-disabled={busy || undefined}
              onClick={() => choose(b.verdict)}
            >
              {b.label}
            </button>
          ))}
        </div>
        <p role="status" className="hint">
          {message}
        </p>
        {error && (
          <p role="alert" className="alert">
            {error}
          </p>
        )}
      </div>
    </li>
  );
}

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: Match[] };

/** Loads matches (all of the caller's, or one listing's) and keeps them in state. */
export function useMatches(listingId?: string) {
  const [state, setState] = useState<State>({ status: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    (listingId ? matches.forListing(listingId, controller.signal) : matches.mine(controller.signal))
      .then(({ items }) => setState({ status: "ready", items }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, [listingId]);
  return state;
}

export function MatchList({ items }: { items: Match[] }) {
  return (
    <ul className="matches">
      {items.map((m) => (
        <MatchCard key={m.id} match={m} />
      ))}
    </ul>
  );
}

export function MatchesProblem() {
  return (
    <p role="alert" className="alert">
      Could not load matches. Check your connection and try again.
    </p>
  );
}
