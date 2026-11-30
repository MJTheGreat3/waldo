import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router";

import { notifications } from "../api";

/** Pages that change the count (the notifications page) send this to update the link. */
export const NOTIFICATIONS_CHANGED = "waldo:notifications-changed";

/** "Notifications" in the header, with the unread count, checked again on each page. */
export default function NotificationsLink() {
  const { pathname } = useLocation();
  const [unread, setUnread] = useState(0);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    const bump = () => setVersion((v) => v + 1);
    window.addEventListener(NOTIFICATIONS_CHANGED, bump);
    return () => window.removeEventListener(NOTIFICATIONS_CHANGED, bump);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    notifications
      .mine(controller.signal)
      .then((page) => setUnread(page.unread))
      // A missing count is not worth an error in the header.
      .catch(() => {});
    return () => controller.abort();
  }, [pathname, version]);

  return (
    <NavLink to="/notifications" aria-label={unread ? `Notifications, ${unread} unread` : undefined}>
      Notifications
      {unread > 0 && (
        <span className="count" aria-hidden="true">
          {unread}
        </span>
      )}
    </NavLink>
  );
}
