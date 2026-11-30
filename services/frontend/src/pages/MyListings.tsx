import { useEffect, useState } from "react";
import { Link } from "react-router";

import { usePageTitle } from "../a11y";
import { listings, photoSrc, type Listing } from "../api";
import { formatDate } from "../listings/dates";
import { KindBadge, StatusBadge } from "../listings/StatusBadge";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: Listing[] };

export default function MyListings() {
  usePageTitle("My listings");
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    listings
      .mine(controller.signal)
      .then(({ items }) => setState({ status: "ready", items }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="card wide">
      <div className="title-row">
        <h1>My listings</h1>
        <Link className="button" to="/listings/new">
          New listing
        </Link>
      </div>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load your listings. Check your connection and try again.
        </p>
      )}
      {state.status === "ready" && state.items.length === 0 && (
        <p>
          You haven't listed anything yet. <Link to="/listings/new?kind=lost">Report something you lost</Link> or{" "}
          <Link to="/listings/new?kind=found">something you found</Link>.
        </p>
      )}
      {state.status === "ready" && state.items.length > 0 && (
        <ul className="listing-list">
          {state.items.map((item) => (
            <li key={item.id}>
              {item.photos.length ? (
                <img className="thumb" src={photoSrc(item.photos[0].thumb_url)} alt="" loading="lazy" />
              ) : (
                <span className="thumb empty" aria-hidden="true" />
              )}
              <Link to={`/listings/${item.id}`}>{item.title}</Link>
              <span className="badges">
                <KindBadge kind={item.kind} /> <StatusBadge status={item.status} />
              </span>
              <small className="hint">Updated {formatDate(item.updated_at)}</small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
