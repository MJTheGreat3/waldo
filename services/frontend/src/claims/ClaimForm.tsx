import { useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { useFocusOnChange } from "../a11y";
import { claims, type Listing } from "../api";
import { useAuth } from "../auth/AuthContext";
import { fieldErrors, formError } from "../auth/errors";
import { TextAreaField } from "../components/Field";
import { claimVerb, proofHint } from "./claimText";

export type ClaimCreatedState = { claimCreated?: boolean };

/** On someone else's active listing: start a claim with private proof (FR-018, FR-019). */
export default function ClaimForm({ listing }: { listing: Listing }) {
  const { status } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [proof, setProof] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const start = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  // Opening the form moves focus into it; cancelling brings it back to the button.
  useFocusOnChange(open, () => (open ? formRef.current?.querySelector("textarea") : start.current));

  if (listing.is_owner || listing.status !== "active") return null;
  const verb = claimVerb(listing.kind);

  if (status !== "signed-in") {
    const next = encodeURIComponent(location.pathname);
    return (
      <p className="claim-start">
        {listing.kind === "found" ? "Is this yours?" : "Did you find this?"}{" "}
        <Link to={`/login?next=${next}`}>Sign in to send a claim</Link>
      </p>
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setFields({});
    try {
      const claim = await claims.create(listing.id, proof.trim());
      navigate(`/claims/${claim.id}`, { state: { claimCreated: true } satisfies ClaimCreatedState });
    } catch (err) {
      setFields(fieldErrors(err));
      setError(formError(err));
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <div className="actions">
        <button ref={start} type="button" onClick={() => setOpen(true)}>
          {verb}
        </button>
      </div>
    );
  }
  return (
    <form ref={formRef} className="claim-form" onSubmit={submit} noValidate aria-labelledby="claim-form-title">
      <h2 id="claim-form-title">{verb}</h2>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <TextAreaField
        label="Private details"
        hint={proofHint(listing.kind)}
        error={fields.proof}
        value={proof}
        onChange={(e) => setProof(e.target.value)}
        required
        minLength={20}
        maxLength={2000}
        rows={5}
      />
      <div className="actions">
        <button type="submit" disabled={busy || proof.trim().length < 20}>
          Send claim
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => setOpen(false)}>
          Cancel
        </button>
        <small className="hint">At least 20 characters.</small>
      </div>
    </form>
  );
}
