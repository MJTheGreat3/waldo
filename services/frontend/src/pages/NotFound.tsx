import { Link } from "react-router";

import { usePageTitle } from "../a11y";

export default function NotFound() {
  usePageTitle("Page not found");
  return (
    <section className="hero">
      <h1>Page not found</h1>
      <p>
        <Link to="/">Back to the home page</Link>
      </p>
    </section>
  );
}
