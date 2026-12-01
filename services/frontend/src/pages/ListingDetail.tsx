import { useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router";

import { useFocusOnChange, usePageTitle } from "../a11y";
import { listings, type Listing } from "../api";
import { formError } from "../auth/errors";
import ClaimForm from "../claims/ClaimForm";
import ListingClaims from "../claims/ListingClaims";
import ModeratorActions from "../moderation/ModeratorActions";
import ReportForm from "../moderation/ReportForm";
import { formatDate, formatRange } from "../listings/dates";
import { categoryLabel, EDITABLE } from "../listings/labels";
import LoadProblem from "../listings/LoadProblem";
import { MatchesProblem, MatchList, useMatches } from "../listings/MatchCard";
import PhotoGallery from "../listings/PhotoGallery";
import PhotoManager from "../listings/PhotoManager";
import { RejectedList } from "../listings/PhotoPicker";
import { KindBadge, StatusBadge } from "../listings/StatusBadge";
import { useListing } from "../listings/useListing";
import type { CreatedState } from "./NewListing";

const OWNER_NOTES: Partial<Record<Listing["status"], string>> = {
  draft: "Only you can see this draft. Publish it so others can find it.",
  claim_pending: "You accepted a claim. Arrange the hand-over in the claim, then mark the item returned.",
  resolved: "The item was returned through a claim.",
  closed: "You withdrew this listing. Only you can see it now.",
  hidden: "A moderator has hidden this listing while it is reviewed.",
  removed: "A moderator removed this listing.",
};

type ActionsProps = { listing: Listing; onChange: (l: Listing) => void; onDone: (message: string) => void };

const DONE = { publish: "Published. Anyone can find this listing now.", withdraw: "Withdrawn." };

function OwnerActions({ listing, onChange, onDone }: ActionsProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const withdraw = useRef<HTMLButtonElement>(null);
  const keep = useRef<HTMLButtonElement>(null);
  // The button pressed is replaced, so focus follows to its counterpart.
  useFocusOnChange(confirming, () => (confirming ? keep : withdraw).current);

  async function run(action: "publish" | "withdraw") {
    setBusy(true);
    setError(null);
    try {
      onChange(await listings[action](listing.id));
      setConfirming(false);
      onDone(DONE[action]);
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  if (!EDITABLE.has(listing.status)) return null;
  const hasPhoto = listing.photos.length > 0;
  return (
    <div className="actions">
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {listing.status === "draft" && (
        <>
          <button
            type="button"
            disabled={busy || !hasPhoto}
            aria-describedby={hasPhoto ? undefined : "publish-needs-photo"}
            onClick={() => run("publish")}
          >
            Publish
          </button>
          {!hasPhoto && (
            <small id="publish-needs-photo" className="hint">
              Add a photo below to publish.
            </small>
          )}
        </>
      )}
      <Link className="button secondary" to={`/listings/${listing.id}/edit`}>
        Edit
      </Link>
      {confirming ? (
        <span className="confirm">
          Withdraw this listing? It can't be published again.{" "}
          <button type="button" className="danger" disabled={busy} onClick={() => run("withdraw")}>
            Yes, withdraw
          </button>{" "}
          <button ref={keep} type="button" className="secondary" disabled={busy} onClick={() => setConfirming(false)}>
            Keep it
          </button>
        </span>
      ) : (
        <button ref={withdraw} type="button" className="secondary" disabled={busy} onClick={() => setConfirming(true)}>
          Withdraw
        </button>
      )}
    </div>
  );
}

/** The owner's view of what this listing may be. Matching runs only on active listings. */
function ListingMatches({ listingId }: { listingId: string }) {
  const state = useMatches(listingId);
  return (
    <section className="listing-matches" aria-labelledby="matches-title">
      <h2 id="matches-title">Possible matches</h2>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && <MatchesProblem />}
      {state.status === "ready" &&
        (state.items.length ? (
          <>
            <p className="hint">Suggestions, not certainties. Look at each one and say whether it is the item.</p>
            <MatchList items={state.items} />
          </>
        ) : (
          <p className="hint">
            No matches yet. Waldo looks again whenever this listing or a new one changes, so check back later.
          </p>
        ))}
    </section>
  );
}

export default function ListingDetail() {
  const { id = "" } = useParams();
  const location = useLocation();
  const { state, setListing } = useListing(id);
  usePageTitle(state.status === "ready" ? state.listing.title : state.status === "missing" ? "Listing not found" : "Listing");
  // After publishing or withdrawing, the button pressed is gone; focus moves to what happened.
  const [done, setDone] = useState<string | null>(null);
  const doneRef = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(done, () => doneRef.current);

  if (state.status !== "ready") return <LoadProblem status={state.status} />;
  const { listing } = state;
  const createdState = location.state as CreatedState | null;
  const created = createdState?.created && listing.status === "draft";
  const note = listing.is_owner
    ? OWNER_NOTES[listing.status]
    : listing.status === "claim_pending"
      ? "Someone's claim on this listing has been accepted, so it takes no new claims for now."
      : listing.status === "hidden"
        ? "Hidden by a moderator. Only its owner and moderators can see it."
        : listing.status === "removed"
          ? "Removed by a moderator."
          : undefined;

  return (
    <article className="card wide">
      {created && (
        <p role="status" className="notice" data-page-focus>
          Saved as a draft.
        </p>
      )}
      {created && <RejectedList items={createdState?.failedUploads ?? []} />}
      <p className="badges">
        <KindBadge kind={listing.kind} /> <StatusBadge status={listing.status} />
      </p>
      <h1>{listing.title}</h1>
      {done && (
        <p ref={doneRef} role="status" className="notice">
          {done}
        </p>
      )}
      {note && <p className="notice">{note}</p>}
      {listing.is_owner && <OwnerActions listing={listing} onChange={setListing} onDone={setDone} />}
      <ClaimForm listing={listing} />
      <ModeratorActions listing={listing} onChange={setListing} />
      <PhotoGallery photos={listing.photos} title={listing.title} />
      <dl className="details">
        <dt>Category</dt>
        <dd>{categoryLabel(listing.category)}</dd>
        <dt>Where</dt>
        <dd>{listing.area}</dd>
        <dt>When</dt>
        <dd>{formatRange(listing.occurred_from, listing.occurred_to)}</dd>
        {listing.published_at && (
          <>
            <dt>Published</dt>
            <dd>{formatDate(listing.published_at)}</dd>
          </>
        )}
      </dl>
      <h2>Description</h2>
      <p className="description">{listing.description}</p>
      {listing.is_owner && listing.status !== "draft" && <ListingClaims listingId={listing.id} />}
      {listing.is_owner && listing.status === "active" && <ListingMatches listingId={listing.id} />}
      {listing.is_owner && EDITABLE.has(listing.status) && <PhotoManager listing={listing} onChange={setListing} />}
      <ReportForm listing={listing} />
    </article>
  );
}
