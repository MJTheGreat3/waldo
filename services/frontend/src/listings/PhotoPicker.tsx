import { useEffect, useId, useMemo, useState, type ChangeEvent } from "react";

import { ACCEPT, MAX_PHOTOS, sortFiles, type Rejected } from "./photoRules";

export function RejectedList({ items }: { items: Rejected[] }) {
  if (!items.length) return null;
  return (
    <div role="alert" className="alert">
      <p>{items.length === 1 ? "This photo wasn't added:" : "These photos weren't added:"}</p>
      <ul>
        {items.map((item, i) => (
          <li key={`${item.name}-${i}`}>
            {item.name}: {item.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Previews for files that are picked but not uploaded yet. Object URLs are freed when they go. */
function usePreviews(files: File[]) {
  const urls = useMemo(() => files.map((f) => URL.createObjectURL(f)), [files]);
  useEffect(() => () => urls.forEach((u) => URL.revokeObjectURL(u)), [urls]);
  return urls;
}

type Props = { files: File[]; onChange: (files: File[]) => void; disabled?: boolean };

/** Choose photos for a new listing, see them and remove any before saving. */
export default function PhotoPicker({ files, onChange, disabled }: Props) {
  const id = useId();
  const [rejected, setRejected] = useState<Rejected[]>([]);
  const previews = usePreviews(files);
  const room = MAX_PHOTOS - files.length;

  function pick(event: ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(event.target.files ?? []);
    // Clear the input so picking the same file again still fires a change.
    event.target.value = "";
    const { accepted, rejected } = sortFiles(picked, room);
    setRejected(rejected);
    if (accepted.length) onChange([...files, ...accepted]);
  }

  return (
    <fieldset className="field photos-field">
      <legend>Photos</legend>
      <small id={`${id}-hint`} className="hint">
        Up to {MAX_PHOTOS} JPEG, PNG or WebP photos, 5 MB each. You need at least one to publish. Location and camera
        details are removed when they are uploaded.
      </small>
      {files.length > 0 && (
        <ul className="photo-grid">
          {files.map((file, i) => (
            <li key={previews[i]}>
              <img src={previews[i]} alt={`Selected photo ${i + 1}: ${file.name}`} />
              <button
                type="button"
                className="secondary small"
                disabled={disabled}
                onClick={() => onChange(files.filter((_, j) => j !== i))}
                aria-label={`Remove ${file.name}`}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <RejectedList items={rejected} />
      {room > 0 ? (
        <label className="button secondary file-button">
          {files.length ? "Add more photos" : "Choose photos"}
          <input
            type="file"
            accept={ACCEPT}
            multiple
            disabled={disabled}
            onChange={pick}
            aria-describedby={`${id}-hint`}
            className="visually-hidden"
          />
        </label>
      ) : (
        <p className="hint">That's the most a listing can have.</p>
      )}
    </fieldset>
  );
}
