import { useState } from "react";

import { photoSrc, type Photo } from "../api";

/** One large photo with thumbnails to switch between them. */
export default function PhotoGallery({ photos, title }: { photos: Photo[]; title: string }) {
  const [selected, setSelected] = useState(0);
  if (!photos.length) return null;
  // A photo may have been removed since it was selected.
  const index = Math.min(selected, photos.length - 1);
  const photo = photos[index];

  return (
    <figure className="gallery">
      <img
        className="gallery-main"
        src={photoSrc(photo.url)}
        width={photo.width}
        height={photo.height}
        alt={photos.length > 1 ? `${title}, photo ${index + 1} of ${photos.length}` : title}
      />
      {photos.length > 1 && (
        <ul className="gallery-thumbs" aria-label="Photos">
          {photos.map((p, i) => (
            <li key={p.id}>
              <button
                type="button"
                className="thumb-button"
                aria-label={`Show photo ${i + 1}`}
                aria-pressed={i === index}
                onClick={() => setSelected(i)}
              >
                <img src={photoSrc(p.thumb_url)} alt="" loading="lazy" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}
