import { useRef, useState, type FormEvent } from "react";

import { useFocusOnChange } from "../a11y";
import { reports, type Listing, type ReportReason } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formError } from "../auth/errors";
import { SelectField, TextAreaField } from "../components/Field";
import { PUBLIC } from "../listings/labels";
import { REASONS } from "./text";

/** FR-022: a signed-in user tells the moderators something is wrong with a listing. */
export default function ReportForm({ listing }: { listing: Listing }) {
  const { status } = useAuth();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<ReportReason>("suspicious");
  const [details, setDetails] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const start = useRef<HTMLButtonElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const done = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(open, () => (open ? form.current?.querySelector("select") : start.current));
  useFocusOnChange(sent, () => done.current);

  if (status !== "signed-in" || listing.is_owner || !PUBLIC.has(listing.status)) return null;
  if (sent) {
    return (
      <p ref={done} role="status" className="notice report-sent">
        Thanks. A moderator will look at this listing. The owner isn't told who reported it.
      </p>
    );
  }
  if (!open) {
    return (
      <p className="report-start">
        <button ref={start} type="button" className="link" onClick={() => setOpen(true)}>
          Report this listing
        </button>
      </p>
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await reports.create(listing.id, reason, details.trim() || undefined);
      setSent(true);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form ref={form} className="report-form" onSubmit={submit} noValidate aria-labelledby="report-title">
      <h2 id="report-title">Report this listing</h2>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <SelectField
        label="What is wrong?"
        options={REASONS}
        value={reason}
        onChange={(e) => setReason(e.target.value as ReportReason)}
      />
      <TextAreaField
        label="Details (optional)"
        hint="Anything that helps a moderator decide. Only moderators see this."
        value={details}
        onChange={(e) => setDetails(e.target.value)}
        maxLength={1000}
        rows={3}
      />
      <div className="actions">
        <button type="submit" disabled={busy}>
          Send report
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}
