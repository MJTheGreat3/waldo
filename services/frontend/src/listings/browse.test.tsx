import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Listing, ListingResults } from "../api";
import { ANONYMOUS, READY, mockApi, renderApp } from "../test-utils";
import { readFilters, toBrowseParams, toSearchParams } from "./browseFilters";

afterEach(() => vi.unstubAllGlobals());

const PHOTO = { id: "p-1", width: 800, height: 600, url: "/photos/p-1", thumb_url: "/photos/p-1/thumb" };

function listing(n: number, overrides: Partial<Listing> = {}): Listing {
  return {
    id: `l-${n}`,
    photos: [PHOTO],
    kind: "found",
    title: `Black umbrella ${n}`,
    description: "Folding umbrella with a wooden handle.",
    category: "accessories",
    area: "Lecture hall B",
    occurred_from: "2026-11-20T09:00:00Z",
    occurred_to: "2026-11-20T11:00:00Z",
    status: "active",
    created_at: "2026-11-21T10:00:00Z",
    updated_at: "2026-11-21T10:00:00Z",
    published_at: "2026-11-21T10:00:00Z",
    is_owner: false,
    ...overrides,
  };
}

function page(items: Listing[], total = items.length, pageNo = 1): ListingResults {
  return { items, total, page: pageNo, page_size: 20 };
}

/** The query of every browse request so far. */
function browseQueries(api: ReturnType<typeof mockApi>) {
  return api.mock.calls
    .map(([url]) => String(url))
    .filter((url) => url === "/api/listings" || url.startsWith("/api/listings?"))
    .map((url) => new URLSearchParams(url.split("?")[1] ?? ""));
}

const lastQuery = (api: ReturnType<typeof mockApi>) => Object.fromEntries(browseQueries(api).at(-1)!);

describe("browse page", () => {
  it("shows public listings as cards that link to each listing", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([listing(1), listing(2, { kind: "lost", photos: [] })]) } });
    renderApp("/listings");
    expect(await screen.findByRole("status")).toHaveTextContent("2 listings");
    const cards = within(screen.getByRole("list", { name: "" }) as HTMLElement).getAllByRole("listitem");
    expect(cards).toHaveLength(2);
    expect(within(cards[0]).getByRole("link", { name: "Black umbrella 1" })).toHaveAttribute("href", "/listings/l-1");
    expect(within(cards[0]).getByText("Accessories · Lecture hall B")).toBeInTheDocument();
    expect(cards[0].querySelector("img")).toHaveAttribute("src", "/api/photos/p-1/thumb");
    expect(cards[1].querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Browse" })).toHaveAttribute("href", "/listings");
  });

  it("sends the search and filters, and keeps them in the URL", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([listing(1)]) } });
    renderApp("/listings");
    await screen.findByText("1 listing");
    const user = userEvent.setup();
    await user.type(screen.getByRole("searchbox", { name: "Search" }), "black umbrella");
    await user.selectOptions(screen.getByRole("combobox", { name: "Type" }), "found");
    await user.selectOptions(screen.getByRole("combobox", { name: "Category" }), "accessories");
    await user.type(screen.getByRole("textbox", { name: "Area" }), "hall");
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-18" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-11-20" } });
    await user.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => expect(lastQuery(api).q).toBe("black umbrella"));
    expect(lastQuery(api)).toEqual({
      q: "black umbrella",
      kind: "found",
      category: "accessories",
      area: "hall",
      // The start and end of those days where the browser is.
      from: new Date("2026-11-18T00:00:00").toISOString(),
      to: new Date("2026-11-20T23:59:59.999").toISOString(),
    });
    // With words to match, the best matches come first.
    expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveValue("relevance");
    expect(screen.getByRole("link", { name: "Clear search and filters" })).toBeInTheDocument();
  });

  it("reads filters from the URL and ignores values it doesn't know", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([]) } });
    renderApp("/listings?q=keys&kind=stolen&category=keys&page=abc&from=yesterday");
    await screen.findByText(/No listings match/);
    expect(lastQuery(api)).toEqual({ q: "keys", category: "keys" });
    expect(screen.getByRole("searchbox", { name: "Search" })).toHaveValue("keys");
    expect(screen.getByRole("combobox", { name: "Type" })).toHaveValue("");
  });

  it("says when nothing has been listed at all", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([]) } });
    renderApp("/listings");
    expect(await screen.findByRole("status")).toHaveTextContent("Nothing has been listed yet.");
    expect(screen.queryByRole("link", { name: "Clear search and filters" })).not.toBeInTheDocument();
  });

  it("clears every filter", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([]) } });
    renderApp("/listings?q=keys&area=gym");
    await screen.findByText(/No listings match/);
    await userEvent.click(screen.getByRole("link", { name: "Clear search and filters" }));
    await waitFor(() => expect(lastQuery(api)).toEqual({}));
    expect(screen.getByRole("searchbox", { name: "Search" })).toHaveValue("");
    expect(screen.getByRole("textbox", { name: "Area" })).toHaveValue("");
  });

  it("refuses a date range that ends before it starts, without asking the api", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([]) } });
    renderApp("/listings?from=2026-11-20&to=2026-11-18");
    expect(await screen.findByRole("alert")).toHaveTextContent("The first date must be on or before the second.");
    expect(browseQueries(api)).toHaveLength(0);
  });

  it("pages through the results", async () => {
    const api = mockApi({
      ...READY,
      ...ANONYMOUS,
      "GET /listings": { body: page([listing(1)], 45) },
      "GET /listings?page=2": { body: page([listing(21)], 45, 2) },
    });
    renderApp("/listings");
    expect(await screen.findByText("Page 1 of 3")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Previous page" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "Next page" }));
    expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
    expect(lastQuery(api)).toEqual({ page: "2" });
    expect(screen.getByRole("link", { name: "Previous page" })).toBeInTheDocument();
    // Focus goes to the results, so keyboard and screen reader users start there.
    await waitFor(() => expect(screen.getByRole("heading", { name: "Results" })).toHaveFocus());
  });

  it("changes the order straight away and goes back to page 1", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([listing(1)], 45) } });
    renderApp("/listings?page=2");
    await screen.findByText("Page 2 of 3");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Sort by" }), "oldest");
    await waitFor(() => expect(lastQuery(api)).toEqual({ sort: "oldest" }));
    // Best match only makes sense with words to match.
    expect(screen.queryByRole("option", { name: "Best match" })).not.toBeInTheDocument();
  });

  it("says when the listings can't be loaded", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { status: 503, body: { detail: "Unavailable" } } });
    renderApp("/listings");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load listings.");
  });

  it("searches from the home page", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "GET /listings": { body: page([listing(1)]) } });
    renderApp("/");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search listings" }), "  umbrella {Enter}");
    expect(await screen.findByRole("heading", { name: "Browse listings" })).toBeInTheDocument();
    await waitFor(() => expect(lastQuery(api)).toEqual({ q: "umbrella" }));
  });
});

describe("browse filters", () => {
  it("round-trip through the URL without the defaults", () => {
    const filters = readFilters(new URLSearchParams("q=+keys+&kind=lost&page=3&sort=oldest&to=2026-11-02"));
    expect(filters).toEqual({ q: "keys", kind: "lost", category: "", area: "", from: "", to: "2026-11-02", sort: "oldest", page: 3 });
    expect(toSearchParams(filters).toString()).toBe("q=keys&kind=lost&to=2026-11-02&sort=oldest&page=3");
    expect(toSearchParams({ ...filters, page: 1 }).has("page")).toBe(false);
  });

  it("leave out what the api doesn't need", () => {
    expect(toBrowseParams(readFilters(new URLSearchParams("page=0&kind=&q=")))).toEqual({});
  });
});
