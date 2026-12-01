import { useEffect, useState } from "react";
import { Link } from "react-router";

import { usePageTitle } from "../a11y";
import { claims, type ClaimSummary } from "../api";
import { ClaimBadge } from "../claims/ClaimBadge";
import { formatDate } from "../listings/dates";
import { KindBadge } from "../listings/StatusBadge";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: ClaimSummary[] };

function Group({ title, items, empty }: { title: string; items: ClaimSummary[]; empty: string }) {
  return (
    <section className="claim-group">
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="hint">{empty}</p>
      ) : (
        <ul className="listing-list">
          {items.map((c) => (
            <li key={c.id}>
              <Link to={`/claims/${c.id}`}>{c.listing.title}</Link>
              <span className="badges">
                <KindBadge kind={c.listing.kind} /> <ClaimBadge status={c.status} />
              </span>
              <small className="hint">Updated {formatDate(c.updated_at)}</small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Claims the reader made, and claims on the reader's listings. */
export default function Claims() {
  usePageTitle("Claims");
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    claims
      .mine(controller.signal)
      .then(({ items }) => setState({ status: "ready", items }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="card wide">
      <h1>Claims</h1>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load your claims. Check your connection and try again.
        </p>
      )}
      {state.status === "ready" && (
        <>
          <Group
            title="On your listings"
            items={state.items.filter((c) => c.role === "owner")}
            empty="Nobody has claimed one of your listings yet."
          />
          <Group
            title="Made by you"
            items={state.items.filter((c) => c.role === "claimant")}
            empty="When a listing looks like yours, open it and send a claim."
          />
        </>
      )}
    </section>
  );
}
