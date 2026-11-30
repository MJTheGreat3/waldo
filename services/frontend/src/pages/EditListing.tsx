import { Link, useNavigate, useParams } from "react-router";

import { usePageTitle } from "../a11y";
import { listings, type ListingInput } from "../api";
import { EDITABLE, STATUS_LABELS } from "../listings/labels";
import ListingForm from "../listings/ListingForm";
import LoadProblem from "../listings/LoadProblem";
import { useListing } from "../listings/useListing";

export default function EditListing() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { state } = useListing(id);
  usePageTitle(state.status === "ready" ? `Edit ${state.listing.title}` : "Edit listing");

  if (state.status !== "ready") return <LoadProblem status={state.status} />;
  const { listing } = state;
  // Only the owner gets here through the UI; anyone else is told it's missing.
  if (!listing.is_owner) return <LoadProblem status="missing" />;

  async function save(values: Partial<ListingInput>) {
    if (Object.keys(values).length) await listings.update(listing.id, values);
    navigate(`/listings/${listing.id}`);
  }

  return (
    <section className="card wide">
      <h1>Edit listing</h1>
      {EDITABLE.has(listing.status) ? (
        <ListingForm listing={listing} submitLabel="Save changes" busyLabel="Saving…" onSubmit={save} />
      ) : (
        <p role="alert" className="alert">
          A listing that is {STATUS_LABELS[listing.status].toLowerCase()} can't be edited.{" "}
          <Link to={`/listings/${listing.id}`}>Back to the listing</Link>
        </p>
      )}
    </section>
  );
}
