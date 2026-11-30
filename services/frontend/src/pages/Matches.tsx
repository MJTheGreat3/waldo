import { Link } from "react-router";

import { usePageTitle } from "../a11y";
import type { Match } from "../api";
import { MatchesProblem, MatchList, useMatches } from "../listings/MatchCard";

/** The caller's matches, grouped under their listings; the group with the best match first. */
function byListing(items: Match[]) {
  const groups = new Map<string, { listing: Match["listing"]; items: Match[] }>();
  for (const m of items) {
    const group = groups.get(m.listing.id) ?? { listing: m.listing, items: [] };
    group.items.push(m);
    groups.set(m.listing.id, group);
  }
  // The api sends the best first, so each group's first item is its best.
  return [...groups.values()];
}

export default function Matches() {
  usePageTitle("Matches");
  const state = useMatches();

  return (
    <section className="card wide matches-page">
      <h1>Matches</h1>
      <p className="hint">
        Waldo compares your listings' photos, category, place and time with what others have reported. These are
        suggestions, not certainties: look at the photos and details yourself, and tell us whether each one is your
        item.
      </p>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && <MatchesProblem />}
      {state.status === "ready" && state.items.length === 0 && (
        <p>
          No matches yet. Waldo looks for them whenever you publish or change a listing, so check back later. See{" "}
          <Link to="/me/listings">your listings</Link>.
        </p>
      )}
      {state.status === "ready" &&
        byListing(state.items).map(({ listing, items }) => (
          <section key={listing.id} aria-labelledby={`for-${listing.id}`} className="match-group">
            <h2 id={`for-${listing.id}`}>
              For your {listing.kind} item: <Link to={`/listings/${listing.id}`}>{listing.title}</Link>
            </h2>
            <MatchList items={items} />
          </section>
        ))}
    </section>
  );
}
