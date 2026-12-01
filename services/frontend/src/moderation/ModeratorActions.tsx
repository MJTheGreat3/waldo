import { useRef, useState } from "react";

import { useFocusOnChange } from "../a11y";
import { moderation, type Listing, type ListingModeration } from "../api";
import { useAuth } from "../auth/AuthContext";
import { formError } from "../auth/errors";
import { TextAreaField } from "../components/Field";
import { PUBLIC } from "../listings/labels";
import { isModerator } from "./text";

const DONE: Record<ListingModeration, string> = {
  hide: "Hidden. Only its owner and moderators can see it now.",
  restore: "Restored to where it was before it was hidden.",
  remove: "Removed for good.",
};

/** On the listing page, for moderators: hide a public listing, or restore or remove a hidden one. */
export default function ModeratorActions({ listing, onChange }: { listing: Listing; onChange: (l: Listing) => void }) {
  const { user } = useAuth();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const doneRef = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(done, () => doneRef.current);

  if (!isModerator(user?.role) || listing.is_owner) return null;
  const actions: ListingModeration[] = PUBLIC.has(listing.status)
    ? ["hide"]
    : listing.status === "hidden"
      ? ["restore", "remove"]
      : [];

  async function run(action: ListingModeration) {
    setBusy(true);
    setError(null);
    try {
      onChange(await moderation.act(listing.id, action, note.trim() || undefined));
      setNote("");
      setConfirmRemove(false);
      setDone(DONE[action]);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="moderator-actions" aria-labelledby="moderator-title">
      <h2 id="moderator-title">Moderation</h2>
      {done && (
        <p ref={doneRef} role="status" className="notice">
          {done}
        </p>
      )}
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {actions.length === 0 ? (
        <p className="hint">This listing was removed. Removal is final.</p>
      ) : (
        <>
          <TextAreaField
            label="Note for the audit trail (optional)"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={500}
            rows={2}
          />
          <div className="actions">
            {actions.includes("hide") && (
              <button type="button" className="danger" disabled={busy} onClick={() => run("hide")}>
                Hide listing
              </button>
            )}
            {actions.includes("restore") && (
              <button type="button" disabled={busy} onClick={() => run("restore")}>
                Restore listing
              </button>
            )}
            {actions.includes("remove") &&
              (confirmRemove ? (
                <span className="confirm">
                  Remove for good? This can't be undone.{" "}
                  <button type="button" className="danger" disabled={busy} onClick={() => run("remove")}>
                    Yes, remove
                  </button>{" "}
                  <button type="button" className="secondary" disabled={busy} onClick={() => setConfirmRemove(false)}>
                    Cancel
                  </button>
                </span>
              ) : (
                <button type="button" className="secondary" disabled={busy} onClick={() => setConfirmRemove(true)}>
                  Remove listing
                </button>
              ))}
          </div>
        </>
      )}
    </section>
  );
}
