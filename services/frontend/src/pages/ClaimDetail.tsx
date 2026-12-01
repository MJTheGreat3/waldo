import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useParams } from "react-router";

import { useFocusOnChange, usePageTitle } from "../a11y";
import { ApiError, claims, type Claim, type ClaimAction } from "../api";
import { fieldErrors, formError } from "../auth/errors";
import { ClaimBadge } from "../claims/ClaimBadge";
import type { ClaimCreatedState } from "../claims/ClaimForm";
import { AUTHOR_LABELS, claimSituation, DECISIONS, WRITE } from "../claims/claimText";
import { TextAreaField } from "../components/Field";
import { formatDate } from "../listings/dates";
import { KindBadge } from "../listings/StatusBadge";

type State = { status: "loading" } | { status: "missing" } | { status: "error" } | { status: "ready"; claim: Claim };

/** The text box goes with whichever writing action the reader has: an answer, a question, or a note. */
function writeAction(actions: ClaimAction[]): ClaimAction | undefined {
  return (["answer", "ask", "message"] as const).find((a) => actions.includes(a));
}

function Thread({ claim }: { claim: Claim }) {
  if (!claim.messages.length) return null;
  return (
    <section aria-labelledby="thread-title">
      <h2 id="thread-title">Messages</h2>
      <ol className="thread">
        {claim.messages.map((m) => (
          <li key={m.id} className={m.author === claim.role ? "mine" : undefined}>
            <p className="hint">
              {m.author === claim.role ? "You" : AUTHOR_LABELS[m.author]} · {formatDate(m.created_at)}
            </p>
            <p className="description">{m.body}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

type ActProps = { claim: Claim; onChange: (c: Claim) => void; onDone: (message: string) => void };

function Write({ claim, onChange, onDone }: ActProps) {
  const action = writeAction(claim.actions);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  if (!action) return null;
  const copy = WRITE[action]!;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setFields({});
    try {
      onChange(await claims.act(claim.id, action!, text.trim()));
      setText("");
      onDone(copy.done);
    } catch (err) {
      setFields(fieldErrors(err));
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="claim-write" onSubmit={submit} noValidate>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <TextAreaField
        label={copy.label}
        hint="Only the two of you and moderators can read this. Don't share more personal details than you need to."
        error={fields.message}
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={2000}
        rows={3}
      />
      <button type="submit" disabled={busy || !text.trim()}>
        {copy.button}
      </button>
    </form>
  );
}

function Decisions({ claim, onChange, onDone }: ActProps) {
  const [confirming, setConfirming] = useState<ClaimAction | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const group = useRef<HTMLDivElement>(null);
  // The pressed button is replaced by the question (or back), so focus follows.
  useFocusOnChange(confirming, () => group.current?.querySelector("button"));
  const available = DECISIONS.filter((d) => claim.actions.includes(d.action));
  if (!available.length) return null;

  async function run(action: ClaimAction, done: string) {
    setBusy(true);
    setError(null);
    try {
      onChange(await claims.act(claim.id, action));
      setConfirming(null);
      onDone(done);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  const asking = available.find((d) => d.action === confirming);
  return (
    <div ref={group} className="actions">
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {asking ? (
        <span className="confirm">
          {asking.confirm}{" "}
          <button
            type="button"
            className={asking.danger ? "danger" : undefined}
            disabled={busy}
            onClick={() => run(asking.action, asking.done)}
          >
            Yes, {asking.label.toLowerCase()}
          </button>{" "}
          <button type="button" className="secondary" disabled={busy} onClick={() => setConfirming(null)}>
            Cancel
          </button>
        </span>
      ) : (
        available.map((d) => (
          <button
            key={d.action}
            type="button"
            className={d.danger ? "secondary" : undefined}
            disabled={busy}
            onClick={() => (d.confirm ? setConfirming(d.action) : run(d.action, d.done))}
          >
            {d.label}
          </button>
        ))
      )}
    </div>
  );
}

/** One claim: its private details, the thread, and what the reader can do (FR-019 to FR-021). */
export default function ClaimDetail() {
  const { id = "" } = useParams();
  const location = useLocation();
  const [state, setState] = useState<State>({ status: "loading" });
  const [done, setDone] = useState<string | null>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(done, () => doneRef.current);
  usePageTitle(state.status === "ready" ? `Claim on ${state.claim.listing.title}` : "Claim");

  useEffect(() => {
    const controller = new AbortController();
    claims
      .get(id, controller.signal)
      .then((claim) => setState({ status: "ready", claim }))
      .catch((err) => {
        if (controller.signal.aborted) return;
        setState({ status: err instanceof ApiError && err.status === 404 ? "missing" : "error" });
      });
    return () => controller.abort();
  }, [id]);

  if (state.status === "loading") return <p role="status">Loading…</p>;
  if (state.status === "missing") {
    return (
      <section className="hero">
        <h1>Claim not found</h1>
        <p>
          It may have been removed, or it belongs to someone else. <Link to="/claims">Your claims</Link>
        </p>
      </section>
    );
  }
  if (state.status === "error") {
    return (
      <p role="alert" className="alert">
        Could not load this claim. Check your connection and try again.
      </p>
    );
  }
  const { claim } = state;
  const created = (location.state as ClaimCreatedState | null)?.claimCreated && claim.status === "pending";
  const onChange = (c: Claim) => {
    setDone(null);
    setState({ status: "ready", claim: c });
  };
  const other = claim.role === "claimant" ? "the listing's owner" : claim.claimant_name;

  return (
    <article className="card wide claim">
      {created && (
        <p role="status" className="notice" data-page-focus>
          Claim sent. The listing's owner has been told, and you'll get a notification when they answer.
        </p>
      )}
      <p className="badges">
        <KindBadge kind={claim.listing.kind} /> <ClaimBadge status={claim.status} />
      </p>
      <h1>
        Claim on <Link to={`/listings/${claim.listing.id}`}>{claim.listing.title}</Link>
      </h1>
      {done && (
        <p ref={doneRef} role="status" className="notice">
          {done}
        </p>
      )}
      <p>{claimSituation(claim.status, claim.role)}</p>
      <dl className="details">
        <dt>Claimant</dt>
        <dd>{claim.role === "claimant" ? "You" : claim.claimant_name}</dd>
        <dt>Listing owner</dt>
        <dd>{claim.role === "owner" ? "You" : claim.owner_name}</dd>
        <dt>Sent</dt>
        <dd>{formatDate(claim.created_at)}</dd>
      </dl>
      <h2>Private details</h2>
      <p className="hint">
        {claim.role === "moderator"
          ? "Shown to you as a moderator. Opening this claim was recorded."
          : `Only you, ${other} and moderators can see this.`}
      </p>
      <p className="description proof">{claim.proof}</p>
      <Decisions claim={claim} onChange={onChange} onDone={setDone} />
      <Thread claim={claim} />
      <Write claim={claim} onChange={onChange} onDone={setDone} />
    </article>
  );
}
