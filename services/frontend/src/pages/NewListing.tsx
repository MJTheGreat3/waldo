import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { usePageTitle } from "../a11y";
import { listings, type ListingInput } from "../api";
import ListingForm from "../listings/ListingForm";
import PhotoPicker from "../listings/PhotoPicker";
import { uploadAll } from "../listings/photoRules";

export type CreatedState = { created: true; failedUploads?: { name: string; reason: string }[] };

export default function NewListing() {
  usePageTitle("New listing");
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const defaultKind = params.get("kind") === "found" ? "found" : "lost";
  const [files, setFiles] = useState<File[]>([]);
  const [busyLabel, setBusyLabel] = useState("Saving…");

  async function create(values: Partial<ListingInput>) {
    setBusyLabel("Saving…");
    const listing = await listings.create(values as ListingInput);
    // The draft exists now. Photo failures are reported on its page, where
    // they can be retried, rather than here, where saving again would make a
    // second draft.
    let done = 0;
    if (files.length) setBusyLabel(`Uploading photos (0 of ${files.length})…`);
    const failedUploads = await uploadAll(listing.id, files, () => {
      done += 1;
      setBusyLabel(`Uploading photos (${done} of ${files.length})…`);
    });
    const state: CreatedState = { created: true, failedUploads };
    navigate(`/listings/${listing.id}`, { state });
  }

  return (
    <section className="card wide">
      <h1>New listing</h1>
      <p className="hint">It's saved as a draft. Nobody else sees it until you publish it.</p>
      <ListingForm listing={null} defaultKind={defaultKind} submitLabel="Save draft" busyLabel={busyLabel} onSubmit={create}>
        <PhotoPicker files={files} onChange={setFiles} />
      </ListingForm>
    </section>
  );
}
