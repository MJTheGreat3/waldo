import { ApiError, photos, type Photo } from "../api";
import { formError } from "../auth/errors";

// Same limits as the api (ADR-003). Checked here first so a wrong file is
// caught before it is sent; the api still decides.
export const MAX_PHOTOS = 5;
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const ACCEPT = PHOTO_TYPES.join(",");

/** Why a file can't be used, or null if it looks fine. */
export function checkFile(file: File): string | null {
  // Some systems leave the type empty; let the api judge those by content.
  if (file.type && !PHOTO_TYPES.includes(file.type)) return "Use a JPEG, PNG or WebP photo.";
  if (file.size > MAX_PHOTO_BYTES) return "Use a photo under 5 MB.";
  if (file.size === 0) return "This file is empty.";
  return null;
}

export type Rejected = { name: string; reason: string };

/** Splits picked files into usable ones (up to `room`) and rejected ones with reasons. */
export function sortFiles(files: File[], room: number) {
  const accepted: File[] = [];
  const rejected: Rejected[] = [];
  for (const file of files) {
    const reason = checkFile(file);
    if (reason) rejected.push({ name: file.name, reason });
    else if (accepted.length >= room) rejected.push({ name: file.name, reason: `A listing can have at most ${MAX_PHOTOS} photos.` });
    else accepted.push(file);
  }
  return { accepted, rejected };
}

/** Uploads one at a time, in order, and keeps going past failures. */
export async function uploadAll(listingId: string, files: File[], onUploaded?: (photo: Photo) => void) {
  const failed: Rejected[] = [];
  for (const file of files) {
    try {
      onUploaded?.(await photos.upload(listingId, file));
    } catch (err) {
      failed.push({ name: file.name, reason: formError(err) });
      // Rate limited or storage down: the rest would fail the same way.
      if (err instanceof ApiError && (err.status === 429 || err.status === 503)) {
        const rest = files.slice(files.indexOf(file) + 1);
        failed.push(...rest.map((f) => ({ name: f.name, reason: "Not uploaded." })));
        break;
      }
    }
  }
  return failed;
}
