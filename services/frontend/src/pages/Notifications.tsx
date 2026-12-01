import { useEffect, useState } from "react";
import { Link } from "react-router";

import { usePageTitle } from "../a11y";
import { notifications, type Notification } from "../api";
import { NOTIFICATIONS_CHANGED } from "../components/NotificationsLink";
import { formatDate } from "../listings/dates";

type State = { status: "loading" } | { status: "error" } | { status: "ready"; items: Notification[] };

function text(n: Notification) {
  switch (n.kind) {
    case "claim_received":
      return `Someone sent a claim on your ${n.listing.kind} item “${n.listing.title}”.`;
    case "claim_update":
      return `There's news on a claim about “${n.listing.title}”.`;
    case "listing_moderated":
      return `A moderator reviewed your ${n.listing.kind} item “${n.listing.title}”. Open it to see its status.`;
    default:
      // Only the reader's own listing is named: the other one may not be public any more.
      return `Waldo found a strong match for your ${n.listing.kind} item “${n.listing.title}”.`;
  }
}

function target(n: Notification) {
  if (n.claim_id) return { to: `/claims/${n.claim_id}`, label: "Open the claim" };
  if (n.kind === "listing_moderated") return { to: `/listings/${n.listing.id}`, label: "Open the listing" };
  return { to: `/listings/${n.listing.id}`, label: "See its matches" };
}

/** The caller's notifications, newest first. Opening the page marks them read. */
export default function Notifications() {
  usePageTitle("Notifications");
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    notifications
      .mine(controller.signal)
      .then((page) => {
        // Shown as they were, "New" included; read from now on.
        setState({ status: "ready", items: page.items });
        if (page.unread) {
          notifications
            .markRead()
            .then(() => window.dispatchEvent(new Event(NOTIFICATIONS_CHANGED)))
            .catch(() => {});
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "error" });
      });
    return () => controller.abort();
  }, []);

  return (
    <section className="card wide">
      <h1>Notifications</h1>
      {state.status === "loading" && <p role="status">Loading…</p>}
      {state.status === "error" && (
        <p role="alert" className="alert">
          Could not load notifications. Check your connection and try again.
        </p>
      )}
      {state.status === "ready" && state.items.length === 0 && (
        <p>Nothing yet. Waldo lets you know here about strong matches for your listings and about claims.</p>
      )}
      {state.status === "ready" && state.items.length > 0 && (
        <ul className="notifications">
          {state.items.map((n) => (
            <li key={n.id} className={n.read ? undefined : "unread"}>
              {!n.read && <span className="badge badge-new">New</span>}
              <p>{text(n)}</p>
              <p className="hint">
                {formatDate(n.created_at)} · <Link to={target(n).to}>{target(n).label}</Link>
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
