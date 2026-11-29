import { Link } from "react-router";

/** What to show when a listing can't be loaded. */
export default function LoadProblem({ status }: { status: "loading" | "missing" | "error" }) {
  if (status === "loading") return <p role="status">Loading…</p>;
  if (status === "missing") {
    return (
      <section className="hero">
        <h1>Listing not found</h1>
        <p>
          It may have been removed, or it isn't published yet. <Link to="/">Back to the home page</Link>
        </p>
      </section>
    );
  }
  return (
    <p role="alert" className="alert">
      Could not load this listing. Check your connection and try again.
    </p>
  );
}
