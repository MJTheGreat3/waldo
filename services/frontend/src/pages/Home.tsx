import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { usePageTitle } from "../a11y";

export default function Home() {
  usePageTitle();
  const navigate = useNavigate();
  const location = useLocation();
  // A one-off message from the page that sent us here, e.g. after deleting an account.
  const notice = (location.state as { notice?: string } | null)?.notice;
  const [q, setQ] = useState("");

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const words = q.trim();
    navigate(words ? `/listings?${new URLSearchParams({ q: words })}` : "/listings");
  }

  return (
    <section className="hero">
      <div>
        {notice && (
          <p role="status" className="notice" data-page-focus>
            {notice}
          </p>
        )}
        <h1>Waldo</h1>
        <p>Lost something? Found something? Let's match them up.</p>
        <p className="actions center">
          <Link className="button" to="/listings/new?kind=lost">
            I lost something
          </Link>
          <Link className="button secondary" to="/listings/new?kind=found">
            I found something
          </Link>
        </p>
        <form role="search" aria-label="Listings" className="home-search" onSubmit={search}>
          <label htmlFor="home-q" className="visually-hidden">
            Search listings
          </label>
          <input id="home-q" type="search" placeholder="Search listings, e.g. blue umbrella" value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} />
          <button type="submit" className="secondary">
            Search
          </button>
        </form>
        <p>
          <Link to="/listings">Browse everything that's been reported</Link>
        </p>
      </div>
    </section>
  );
}
