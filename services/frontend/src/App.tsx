import { useRef, type ReactElement } from "react";
import { NavLink, Route, Routes } from "react-router";

import { focusStatic, useFocusPageOnNavigate } from "./a11y";

import { useAuth } from "./auth/AuthContext";
import RequireAuth from "./auth/RequireAuth";
import Footer from "./components/Footer";
import NotificationsLink from "./components/NotificationsLink";
import UserMenu from "./components/UserMenu";
import Account from "./pages/Account";
import Admin from "./pages/Admin";
import RequireAdmin, { isAdmin } from "./admin/RequireAdmin";
import RequireModerator from "./moderation/RequireModerator";
import { isModerator } from "./moderation/text";
import AuditTrail from "./pages/AuditTrail";
import Browse from "./pages/Browse";
import ClaimDetail from "./pages/ClaimDetail";
import Claims from "./pages/Claims";
import EditListing from "./pages/EditListing";
import Home from "./pages/Home";
import ListingDetail from "./pages/ListingDetail";
import Login from "./pages/Login";
import Matches from "./pages/Matches";
import ModerationQueue from "./pages/ModerationQueue";
import MyListings from "./pages/MyListings";
import NewListing from "./pages/NewListing";
import NotFound from "./pages/NotFound";
import Notifications from "./pages/Notifications";
import Register from "./pages/Register";

function signedIn(page: ReactElement) {
  return <RequireAuth>{page}</RequireAuth>;
}

export default function App() {
  const { status, user } = useAuth();
  const main = useRef<HTMLElement>(null);
  useFocusPageOnNavigate(main);

  return (
    <div className="layout">
      <a
        className="skip-link"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          focusStatic(main.current);
        }}
      >
        Skip to main content
      </a>
      <header className="header">
        <NavLink to="/" className="brand">
          Waldo
        </NavLink>
        <nav aria-label="Main">
          <NavLink to="/" end>
            Home
          </NavLink>
          <NavLink to="/listings" end>
            Browse
          </NavLink>
          {status === "signed-in" && (
            <>
              <NavLink to="/me/listings">My listings</NavLink>
              <NavLink to="/matches">Matches</NavLink>
              <NavLink to="/claims" end>
                Claims
              </NavLink>
              <NotificationsLink />
              <NavLink to="/listings/new">New listing</NavLink>
              {isModerator(user?.role) && <NavLink to="/moderation">Moderation</NavLink>}
              {isAdmin(user?.role) && <NavLink to="/admin">Admin</NavLink>}
            </>
          )}
        </nav>
        <UserMenu />
      </header>
      <main id="main" className="main" ref={main} tabIndex={-1}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/account" element={signedIn(<Account />)} />
          <Route path="/me/listings" element={signedIn(<MyListings />)} />
          <Route path="/matches" element={signedIn(<Matches />)} />
          <Route path="/notifications" element={signedIn(<Notifications />)} />
          <Route path="/claims" element={signedIn(<Claims />)} />
          <Route path="/claims/:id" element={signedIn(<ClaimDetail />)} />
          <Route path="/moderation" element={<RequireModerator><ModerationQueue /></RequireModerator>} />
          <Route
            path="/admin"
            element={
              <RequireAdmin>
                <Admin />
              </RequireAdmin>
            }
          />
          <Route path="/moderation/audit" element={<RequireModerator><AuditTrail /></RequireModerator>} />
          <Route path="/listings" element={<Browse />} />
          <Route path="/listings/new" element={signedIn(<NewListing />)} />
          <Route path="/listings/:id" element={<ListingDetail />} />
          <Route path="/listings/:id/edit" element={signedIn(<EditListing />)} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <Footer />
    </div>
  );
}
