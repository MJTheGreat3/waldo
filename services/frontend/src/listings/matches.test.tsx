import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Listing, Match } from "../api";
import { READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";
import { reasons } from "./matchText";

afterEach(() => vi.unstubAllGlobals());

const PHOTO = { id: "p-9", width: 800, height: 600, url: "/photos/p-9", thumb_url: "/photos/p-9/thumb" };

function listing(id: string, overrides: Partial<Listing> = {}): Listing {
  return {
    id,
    photos: [PHOTO],
    kind: "found",
    title: "Umbrella by the library",
    description: "Folding umbrella with a wooden handle.",
    category: "accessories",
    area: "Library 2nd floor",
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

function match(id: string, overrides: Partial<Match> = {}): Match {
  return {
    id,
    band: "high",
    score: 0.9,
    signals: { visual: 0.92, category: 1, area: 1, time: 1 },
    listing: { id: "mine-1", kind: "lost", title: "Blue umbrella" },
    other: listing(`other-${id}`),
    feedback: null,
    model_version: "1.0.0",
    updated_at: "2026-11-30T07:00:00Z",
    ...overrides,
  };
}

const MINE = listing("mine-1", { kind: "lost", title: "Blue umbrella", is_owner: true });

describe("matches page", () => {
  it("groups matches under the listing they are for, with bands and reasons", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/matches": {
        body: {
          items: [
            match("m1"),
            match("m2", {
              band: "low",
              score: 0.5,
              signals: { visual: 0.4, category: 0, area: 0, time: 0.6 },
              other: listing("other-m2", { title: "Grey umbrella" }),
            }),
            match("m3", {
              listing: { id: "mine-2", kind: "found", title: "Car keys" },
              other: listing("other-m3", { kind: "lost", title: "Lost keys" }),
            }),
          ],
        },
      },
    });
    renderApp("/matches");
    expect(await screen.findByRole("heading", { level: 1, name: "Matches" })).toBeInTheDocument();

    const umbrella = await screen.findByRole("region", { name: "For your lost item: Blue umbrella" });
    const cards = within(umbrella).getAllByRole("listitem").filter((li) => li.classList.contains("match"));
    expect(cards).toHaveLength(2);
    expect(within(cards[0]).getByText("Strong match")).toBeInTheDocument();
    expect(within(cards[0]).getByRole("link", { name: "Umbrella by the library" })).toHaveAttribute(
      "href",
      "/listings/other-m1",
    );
    expect(within(cards[0]).getByRole("list", { name: "Why it may match" })).toHaveTextContent(
      "The photos look very alikeSame categorySame placeAround the same time",
    );
    expect(within(cards[1]).getByText("Weak match")).toBeInTheDocument();
    expect(within(cards[1]).getByRole("group", { name: "Is this your item? Grey umbrella" })).toBeInTheDocument();

    const keys = screen.getByRole("region", { name: "For your found item: Car keys" });
    expect(within(keys).getByRole("group", { name: "Is this the item you found? Lost keys" })).toBeInTheDocument();
    expect(document.title).toBe("Matches · Waldo");
  });

  it("says so when there are none yet", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/matches": { body: { items: [] } } });
    renderApp("/matches");
    expect(await screen.findByText(/No matches yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "your listings" })).toHaveAttribute("href", "/me/listings");
  });

  it("explains a failed load", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/matches": { status: 500, body: {} } });
    renderApp("/matches");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load matches");
  });

  it("is in the main navigation when signed in", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/matches": { body: { items: [] } } });
    renderApp("/");
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(await within(nav).findByRole("link", { name: "Matches" })).toHaveAttribute("href", "/matches");
  });

  it("has no axe violations", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/matches": { body: { items: [match("m1"), match("m2", { feedback: "not_helpful" })] } } });
    renderApp("/matches");
    await screen.findAllByRole("link", { name: "Umbrella by the library" });
    await screen.findByText("ok");
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});

describe("feedback", () => {
  it("saves an answer, shows it as pressed, and takes it back on a second press", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/matches": { body: { items: [match("m1")] } },
      "PUT /matches/m1/feedback": { status: 204 },
      "DELETE /matches/m1/feedback": { status: 204 },
    });
    const user = userEvent.setup();
    renderApp("/matches");
    const yes = await screen.findByRole("button", { name: "Yes, this is it" });
    expect(yes).toHaveAttribute("aria-pressed", "false");

    await user.click(yes);
    expect(await screen.findByText("Saved: you said this is it.")).toBeInTheDocument();
    expect(yes).toHaveAttribute("aria-pressed", "true");
    expect(yes).toHaveFocus();
    const put = api.mock.calls.find(([url, init]) => url === "/api/matches/m1/feedback" && init?.method === "PUT");
    expect(JSON.parse(String(put?.[1]?.body))).toEqual({ verdict: "confirmed" });
    expect(headersOf(api, "PUT", "/matches/m1/feedback")["X-CSRF-Token"]).toBe("csrf-1");

    await user.click(screen.getByRole("button", { name: "No" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "No" })).toHaveAttribute("aria-pressed", "true"));
    expect(yes).toHaveAttribute("aria-pressed", "false");

    await user.click(screen.getByRole("button", { name: "No" }));
    expect(await screen.findByText("Answer removed.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "No" })).toHaveAttribute("aria-pressed", "false");
    expect(api.mock.calls.some(([url, init]) => url === "/api/matches/m1/feedback" && init?.method === "DELETE")).toBe(true);
  });

  it("starts from the saved answer", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/matches": { body: { items: [match("m1", { feedback: "helpful" })] } } });
    renderApp("/matches");
    expect(await screen.findByRole("button", { name: "Could be" })).toHaveAttribute("aria-pressed", "true");
  });

  it("keeps the old answer and says why when saving fails", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/matches": { body: { items: [match("m1")] } },
      "PUT /matches/m1/feedback": { status: 404, body: { detail: "Match not found" } },
    });
    const user = userEvent.setup();
    renderApp("/matches");
    await user.click(await screen.findByRole("button", { name: "Could be" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Match not found");
    expect(screen.getByRole("button", { name: "Could be" })).toHaveAttribute("aria-pressed", "false");
  });
});

describe("matches on the listing page", () => {
  it("shows the owner's active listing's matches", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/mine-1": { body: MINE },
      "GET /listings/mine-1/matches": { body: { items: [match("m1")] } },
    });
    renderApp("/listings/mine-1");
    const section = await screen.findByRole("region", { name: "Possible matches" });
    expect(await within(section).findByRole("link", { name: "Umbrella by the library" })).toBeInTheDocument();
  });

  it("says when there are none yet", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/mine-1": { body: MINE },
      "GET /listings/mine-1/matches": { body: { items: [] } },
    });
    renderApp("/listings/mine-1");
    const section = await screen.findByRole("region", { name: "Possible matches" });
    expect(await within(section).findByText(/No matches yet/)).toBeInTheDocument();
  });

  it("is not shown on drafts", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/mine-1": { body: { ...MINE, status: "draft", published_at: null } },
    });
    renderApp("/listings/mine-1");
    await screen.findByRole("heading", { level: 1, name: "Blue umbrella" });
    expect(screen.queryByRole("region", { name: "Possible matches" })).not.toBeInTheDocument();
    expect(api.mock.calls.some(([url]) => String(url).endsWith("/matches"))).toBe(false);
  });
});

describe("reasons", () => {
  it("puts the signals into words without claiming certainty", () => {
    expect(reasons({ visual: 0.95, category: 1, area: 1, time: 1 })).toEqual([
      "The photos look very alike",
      "Same category",
      "Same place",
      "Around the same time",
    ]);
    expect(reasons({ visual: 0.7, category: 0, area: 0.5, time: 0.6 })).toEqual([
      "The photos look alike",
      "A similar place",
      "A few weeks apart",
    ]);
    expect(reasons({ visual: 0.3, category: 0, area: 0, time: 0.1 })).toEqual(["The photos look a little alike"]);
  });
});
