import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { usePageTitle } from "../a11y";
import { listings, photoSrc, type Listing, type ListingResults, type Sort } from "../api";
import Field, { SelectField } from "../components/Field";
import {
  NO_FILTERS,
  isFiltered,
  rangeError,
  readFilters,
  toBrowseParams,
  toSearchParams,
  type Filters,
} from "../listings/browseFilters";
import { formatDayRange } from "../listings/dates";
import { CATEGORIES, KIND_LABELS, categoryLabel } from "../listings/labels";
import { KindBadge } from "../listings/StatusBadge";

type State = { loading: boolean; results: ListingResults | null; error: string | null };

const KIND_OPTIONS = [
  { value: "", label: "Lost or found" },
  { value: "lost", label: "Lost" },
  { value: "found", label: "Found" },
];
const CATEGORY_OPTIONS = [{ value: "", label: "Any category" }, ...CATEGORIES];

/** Public listings: search, filter, sort and page through them. The URL holds the filters. */
export default function Browse() {
  const [params, setParams] = useSearchParams();
  const key = params.toString();
  const applied = readFilters(params);
  usePageTitle(applied.q ? `Search: ${applied.q}` : "Browse listings");
  // The form's own copy, so typing doesn't search until the form is sent.
  const [draft, setDraft] = useState<Filters>(applied);
  const [state, setState] = useState<State>({ loading: true, results: null, error: null });
  const heading = useRef<HTMLHeadingElement>(null);
  const moveFocus = useRef(false);

  // Back, forward or a link changed the URL: show what it says.
  useEffect(() => setDraft(readFilters(new URLSearchParams(key))), [key]);

  useEffect(() => {
    const filters = readFilters(new URLSearchParams(key));
    const problem = rangeError(filters);
    if (problem) {
      setState({ loading: false, results: null, error: problem });
      return;
    }
    const controller = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    listings
      .browse(toBrowseParams(filters), controller.signal)
      .then((results) => {
        setState({ loading: false, results, error: null });
        if (moveFocus.current) heading.current?.focus();
        moveFocus.current = false;
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setState({ loading: false, results: null, error: "Could not load listings. Check your connection and try again." });
      });
    return () => controller.abort();
  }, [key]);

  function go(next: Filters, focusResults = false) {
    moveFocus.current = focusResults;
    setParams(toSearchParams(next));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    go({ ...draft, page: 1 }, true);
  }

  const set = (name: keyof Filters) => (event: { target: { value: string } }) =>
    setDraft((d) => ({ ...d, [name]: event.target.value }));

  const results = state.results;
  const pages = results ? Math.max(1, Math.ceil(results.total / results.page_size)) : 1;
  const sort: Sort = applied.sort || (applied.q ? "relevance" : "newest");

  return (
    <section className="browse">
      <h1>Browse listings</h1>
      <form role="search" aria-label="Listings" onSubmit={submit} className="browse-form" noValidate>
        <div className="search-row">
          <Field label="Search" type="search" name="q" value={draft.q} onChange={set("q")} maxLength={100} hint="Words from the title, place or description" />
          <button type="submit">Search</button>
        </div>
        <div className="filter-row">
          <SelectField label="Type" name="kind" value={draft.kind} onChange={set("kind")} options={KIND_OPTIONS} />
          <SelectField label="Category" name="category" value={draft.category} onChange={set("category")} options={CATEGORY_OPTIONS} />
          <Field label="Area" name="area" value={draft.area} onChange={set("area")} maxLength={100} />
          <Field label="From" type="date" name="from" value={draft.from} onChange={set("from")} max={draft.to || undefined} />
          <Field label="To" type="date" name="to" value={draft.to} onChange={set("to")} min={draft.from || undefined} />
        </div>
        {isFiltered(applied) && (
          <p>
            <Link to="/listings" onClick={() => setDraft(NO_FILTERS)}>
              Clear search and filters
            </Link>
          </p>
        )}
      </form>

      <div className="title-row">
        <h2 ref={heading} tabIndex={-1}>
          Results
        </h2>
        <SelectField
          label="Sort by"
          name="sort"
          value={sort}
          onChange={(e) => go({ ...applied, sort: e.target.value as Sort, page: 1 })}
          options={[
            ...(applied.q ? [{ value: "relevance", label: "Best match" }] : []),
            { value: "newest", label: "Newest first" },
            { value: "oldest", label: "Oldest first" },
          ]}
        />
      </div>

      <p role="status" className="hint">
        {state.loading ? "Searching…" : results ? countText(results.total, isFiltered(applied)) : ""}
      </p>
      {state.error && (
        <p role="alert" className="alert">
          {state.error}
        </p>
      )}

      {results && results.items.length > 0 && (
        <ul className="results" aria-busy={state.loading}>
          {results.items.map((item) => (
            <ResultCard key={item.id} item={item} />
          ))}
        </ul>
      )}

      {results && results.total > 0 && pages > 1 && (
        <nav className="pager" aria-label="Pages">
          {applied.page > 1 ? (
            <Link to={`?${toSearchParams({ ...applied, page: applied.page - 1 })}`} onClick={() => (moveFocus.current = true)}>
              Previous page
            </Link>
          ) : (
            <span />
          )}
          <span>
            Page {Math.min(applied.page, pages)} of {pages}
          </span>
          {applied.page < pages ? (
            <Link to={`?${toSearchParams({ ...applied, page: applied.page + 1 })}`} onClick={() => (moveFocus.current = true)}>
              Next page
            </Link>
          ) : (
            <span />
          )}
        </nav>
      )}
    </section>
  );
}

function countText(total: number, filtered: boolean): string {
  if (total === 0) return filtered ? "No listings match. Try fewer words or clear some filters." : "Nothing has been listed yet.";
  return `${total} ${total === 1 ? "listing" : "listings"}`;
}

function ResultCard({ item }: { item: Listing }) {
  const thumb = item.photos[0];
  return (
    <li className="result">
      {thumb ? (
        <img src={photoSrc(thumb.thumb_url)} alt="" loading="lazy" width={400} height={400} />
      ) : (
        <span className="result-image empty" aria-hidden="true" />
      )}
      <div className="result-text">
        <KindBadge kind={item.kind} />
        <h3>
          <Link to={`/listings/${item.id}`}>{item.title}</Link>
        </h3>
        <p className="hint">
          {categoryLabel(item.category)} · {item.area}
        </p>
        <p className="hint">
          {KIND_LABELS[item.kind]} {formatDayRange(item.occurred_from, item.occurred_to)}
        </p>
      </div>
    </li>
  );
}
