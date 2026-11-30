import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Listing, Photo } from "./api";
import { ANONYMOUS, READY, SIGNED_IN, mockApi, renderApp } from "./test-utils";

afterEach(() => vi.unstubAllGlobals());

const photo = (n: number): Photo => ({
  id: `p-${n}`,
  width: 800,
  height: 600,
  url: `/photos/p-${n}`,
  thumb_url: `/photos/p-${n}/thumb`,
});

const ACTIVE: Listing = {
  id: "l-1",
  kind: "lost",
  title: "Blue umbrella",
  description: "Folding umbrella with a wooden handle.",
  category: "accessories",
  area: "Library 2nd floor",
  occurred_from: "2026-11-20T09:00:00Z",
  occurred_to: "2026-11-20T11:30:00Z",
  status: "active",
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  published_at: "2026-11-21T11:00:00Z",
  is_owner: true,
  photos: [photo(1), photo(2), photo(3)],
};
const DRAFT: Listing = { ...ACTIVE, status: "draft", published_at: null };

const RESULTS = { "GET /listings": { body: { items: [{ ...ACTIVE, is_owner: false }], total: 1, page: 1, page_size: 20 } } };

/** Runs axe on the page. jsdom has no layout, so contrast is left to the browser scan. */
async function violations() {
  const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

describe("automated checks", () => {
  it.each([
    ["/", "Waldo", ANONYMOUS],
    ["/login", "Sign in", ANONYMOUS],
    ["/register", "Create an account", ANONYMOUS],
    ["/listings", "Browse listings", ANONYMOUS],
    ["/listings/l-1", "Blue umbrella", SIGNED_IN],
    ["/listings/l-1/edit", "Edit listing", SIGNED_IN],
    ["/listings/new", "New listing", SIGNED_IN],
    ["/me/listings", "My listings", SIGNED_IN],
    ["/account", "Your account", SIGNED_IN],
    ["/no/such/page", "Page not found", ANONYMOUS],
  ])("%s has no axe violations", async (path, heading, session) => {
    mockApi({
      ...READY,
      ...session,
      ...RESULTS,
      "GET /listings/l-1": { body: ACTIVE },
      "GET /me/listings": { body: { items: [ACTIVE] } },
    });
    renderApp(path);
    await screen.findByRole("heading", { level: 1, name: heading });
    await screen.findByText("ok"); // the footer's api check, so nothing changes mid-scan
    expect(await violations()).toEqual([]);
  });
});

describe("page titles", () => {
  it.each([
    ["/", "Waldo"],
    ["/login", "Sign in · Waldo"],
    ["/listings", "Browse listings · Waldo"],
    ["/listings?q=umbrella", "Search: umbrella · Waldo"],
    ["/listings/l-1", "Blue umbrella · Waldo"],
    ["/listings/l-2", "Listing not found · Waldo"],
    ["/no/such/page", "Page not found · Waldo"],
  ])("%s is titled %s", async (path, title) => {
    mockApi({ ...READY, ...ANONYMOUS, ...RESULTS, "GET /listings/l-1": { body: { ...ACTIVE, is_owner: false } } });
    renderApp(path);
    await waitFor(() => expect(document.title).toBe(title));
  });
});

describe("focus after navigating", () => {
  it("moves to the new page's heading", async () => {
    mockApi({ ...READY, ...ANONYMOUS, ...RESULTS });
    const user = userEvent.setup();
    renderApp("/");
    await user.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Browse" }));
    expect(screen.getByRole("heading", { level: 1, name: "Browse listings" })).toHaveFocus();
  });

  it("waits for a page that is still loading, then moves to its heading", async () => {
    let answer: (r: Response) => void = () => {};
    const api = mockApi({ ...READY, ...ANONYMOUS, ...RESULTS });
    const plain = api.getMockImplementation()!;
    api.mockImplementation((input, init) =>
      String(input) === "/api/listings/l-1" ? new Promise<Response>((r) => (answer = r)) : plain(input, init),
    );
    const user = userEvent.setup();
    renderApp("/listings");
    await user.click(await screen.findByRole("link", { name: "Blue umbrella" }));
    expect(screen.getByRole("main")).toHaveFocus();
    answer(new Response(JSON.stringify({ ...ACTIVE, is_owner: false }), { headers: { "Content-Type": "application/json" } }));
    expect(await screen.findByRole("heading", { level: 1, name: "Blue umbrella" })).toHaveFocus();
  });

  it("leaves focus alone on the first page load", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/login");
    await screen.findByRole("heading", { name: "Sign in" });
    expect(document.body).toHaveFocus();
  });

  it("offers a skip link to the main content", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    const user = userEvent.setup();
    renderApp("/");
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to main content" });
    expect(skip).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("focus in forms", () => {
  it("goes to the first field with an error", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    const user = userEvent.setup();
    renderApp("/register");
    await user.type(screen.getByLabelText("Name"), "Alice");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByLabelText("Email")).toHaveFocus();
  });

  it("follows the withdraw confirmation in and out", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-1": { body: ACTIVE } });
    const user = userEvent.setup();
    renderApp("/listings/l-1");
    await user.click(await screen.findByRole("button", { name: "Withdraw" }));
    expect(screen.getByRole("button", { name: "Keep it" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(screen.getByRole("button", { name: "Withdraw" })).toHaveFocus();
  });

  it("lands on what happened after publishing", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: DRAFT },
      "POST /listings/l-1/publish": { body: ACTIVE },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-1");
    await user.click(await screen.findByRole("button", { name: "Publish" }));
    expect(await screen.findByText(/^Published\./)).toHaveFocus();
  });

  it("moves to the next photo's button after removing one", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-1": { body: ACTIVE }, "DELETE /listings/l-1/photos/p-2": { status: 204 } });
    const user = userEvent.setup();
    renderApp("/listings/l-1");
    await user.click(await screen.findByRole("button", { name: "Remove photo 2" }));
    // Photo 3 is now the second photo.
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove photo 2" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "Remove photo 3" })).not.toBeInTheDocument();
  });

  it("returns to the delete button when deleting the account is cancelled", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/listings": { body: { items: [] } } });
    const user = userEvent.setup();
    renderApp("/account");
    await user.click(await screen.findByRole("button", { name: "Delete my account…" }));
    expect(screen.getByLabelText("Your password")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Delete my account…" })).toHaveFocus();
  });
});
