import { Link } from "react-router";

export default function Home() {
  return (
    <section className="hero">
      <div>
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
      </div>
    </section>
  );
}
