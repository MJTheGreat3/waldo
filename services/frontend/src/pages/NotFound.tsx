import { Link } from "react-router";

export default function NotFound() {
  return (
    <section className="hero">
      <h1>Page not found</h1>
      <p>
        <Link to="/">Back to the home page</Link>
      </p>
    </section>
  );
}
