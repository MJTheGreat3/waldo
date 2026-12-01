import { useEffect, useState } from "react";
import { Link } from "react-router";

import { claims, type ClaimSummary } from "../api";
import { formatDate } from "../listings/dates";
import { ClaimBadge } from "./ClaimBadge";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: ClaimSummary[] };

/** The owner's view of the claims on one of their listings. */
export default function ListingClaims({ listingId }: { listingId: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    claims
      .mine(controller.signal)
      .then(({ items }) =>
        setState({ status: "ready", items: items.filter((c) => c.role === "owner" && c.listing.id === listingId) }),
      )
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, [listingId]);

  if (state.status === "ready" && state.items.length === 0) return null;
  return (
    <section className="listing-claims" aria-labelledby="claims-title">
      <h2 id="claims-title">Claims</h2>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load the claims on this listing.
        </p>
      )}
      {state.status === "ready" && (
        <ul className="listing-list">
          {state.items.map((c) => (
            <li key={c.id}>
              <Link to={`/claims/${c.id}`}>Claim from {formatDate(c.created_at)}</Link>
              <ClaimBadge status={c.status} />
              <small className="hint">Updated {formatDate(c.updated_at)}</small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
