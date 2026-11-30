import { useEffect, useRef, useState, type ChangeEvent } from "react";

import { focusStatic } from "../a11y";
import { photos as photoApi, photoSrc, type Listing } from "../api";
import { formError } from "../auth/errors";
import { RejectedList } from "./PhotoPicker";
import { ACCEPT, MAX_PHOTOS, sortFiles, uploadAll, type Rejected } from "./photoRules";

type Props = { listing: Listing; onChange: (listing: Listing) => void };

/** The owner's photo controls on a draft or active listing: add and remove. */
export default function PhotoManager({ listing, onChange }: Props) {
  const [busy, setBusy] = useState<string | null>(null);
  const [problems, setProblems] = useState<Rejected[]>([]);
  const [error, setError] = useState<string | null>(null);
  const count = listing.photos.length;
  const room = MAX_PHOTOS - count;
  // The api refuses this too; saying so up front is kinder than a failed click.
  const keepLast = listing.status !== "draft" && count === 1;
  const section = useRef<HTMLElement>(null);
  // The control that was pressed is disabled while busy, or removed, which
  // drops focus. Afterwards it goes to the photo now in the removed one's place
  // (or the one before it), or back to the add button.
  const refocus = useRef<number | "add" | null>(null);

  useEffect(() => {
    const target = refocus.current;
    if (target === null || busy || !section.current) return;
    refocus.current = null;
    const removeButtons = [...section.current.querySelectorAll<HTMLButtonElement>(".photo-grid button:enabled")];
    const add = section.current.querySelector<HTMLInputElement>("input[type=file]");
    const next = target === "add" ? null : removeButtons[Math.min(target, removeButtons.length - 1)];
    focusStatic(next ?? add ?? section.current.querySelector("h2"));
  }, [busy, listing.photos]);

  async function add(event: ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(event.target.files ?? []);
    event.target.value = "";
    const { accepted, rejected } = sortFiles(picked, room);
    setError(null);
    setProblems(rejected);
    if (!accepted.length) return;
    refocus.current = "add";
    setBusy(`Uploading ${accepted.length === 1 ? "photo" : `${accepted.length} photos`}…`);
    let current = listing;
    const failed = await uploadAll(listing.id, accepted, (photo) => {
      current = { ...current, photos: [...current.photos, photo] };
      onChange(current);
    });
    setProblems([...rejected, ...failed]);
    setBusy(null);
  }

  async function remove(photoId: string) {
    setError(null);
    setProblems([]);
    // On failure this is the same photo's button again.
    refocus.current = listing.photos.findIndex((p) => p.id === photoId);
    setBusy("Removing photo…");
    try {
      await photoApi.remove(listing.id, photoId);
      onChange({ ...listing, photos: listing.photos.filter((p) => p.id !== photoId) });
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section ref={section} className="photo-manager" aria-labelledby="photo-manager-title">
      <h2 id="photo-manager-title">
        Photos <small className="hint">{count} of {MAX_PHOTOS}</small>
      </h2>
      {count > 0 && (
        <ul className="photo-grid">
          {listing.photos.map((photo, i) => (
            <li key={photo.id}>
              <img src={photoSrc(photo.thumb_url)} alt={`Photo ${i + 1}`} loading="lazy" />
              <button
                type="button"
                className="secondary small"
                disabled={busy !== null || keepLast}
                onClick={() => remove(photo.id)}
                aria-label={`Remove photo ${i + 1}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {keepLast && <p className="hint">A published listing needs at least one photo. Add another to replace this one.</p>}
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <RejectedList items={problems} />
      {busy && <p role="status">{busy}</p>}
      {room > 0 && (
        <label className={`button secondary file-button${busy ? " disabled" : ""}`}>
          {count ? "Add photos" : "Add a photo"}
          <input
            type="file"
            accept={ACCEPT}
            multiple
            disabled={busy !== null}
            onChange={add}
            className="visually-hidden"
          />
        </label>
      )}
    </section>
  );
}
