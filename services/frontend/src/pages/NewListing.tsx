import { useNavigate, useSearchParams } from "react-router";

import { listings, type ListingInput } from "../api";
import ListingForm from "../listings/ListingForm";

export default function NewListing() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const defaultKind = params.get("kind") === "found" ? "found" : "lost";

  async function create(values: Partial<ListingInput>) {
    const listing = await listings.create(values as ListingInput);
    navigate(`/listings/${listing.id}`, { state: { created: true } });
  }

  return (
    <section className="card wide">
      <h1>New listing</h1>
      <p className="hint">It's saved as a draft. Nobody else sees it until you publish it.</p>
      <ListingForm
        listing={null}
        defaultKind={defaultKind}
        submitLabel="Save draft"
        busyLabel="Saving…"
        onSubmit={create}
      />
    </section>
  );
}
