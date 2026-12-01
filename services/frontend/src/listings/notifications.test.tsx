import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Notification } from "../api";
import { ANONYMOUS, READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

function note(id: string, overrides: Partial<Notification> = {}): Notification {
  return {
    id,
    kind: "strong_match",
    listing: { id: "mine-1", kind: "lost", title: "Blue umbrella" },
    claim_id: null,
    created_at: "2026-11-30T07:00:00Z",
    read: false,
    ...overrides,
  };
}

const nav = () => screen.getByRole("navigation", { name: "Main" });

describe("notifications link", () => {
  it("shows the unread count in its name", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [note("n1"), note("n2")], unread: 2 } } });
    renderApp("/");
    expect(await within(nav()).findByRole("link", { name: "Notifications, 2 unread" })).toHaveAttribute(
      "href",
      "/notifications",
    );
  });

  it("is plain when nothing is unread, and absent when signed out", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [], unread: 0 } } });
    const { unmount } = renderApp("/");
    expect(await within(nav()).findByRole("link", { name: "Notifications" })).toBeInTheDocument();
    unmount();
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/");
    await screen.findByRole("link", { name: "Sign in" });
    expect(within(nav()).queryByRole("link", { name: /Notifications/ })).not.toBeInTheDocument();
  });

  it("checks again on each page", async () => {
    let unread = 1;
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/notifications": () => ({ body: { items: [], unread } }),
      "GET /listings": { body: { items: [], total: 0, page: 1, page_size: 20 } },
    });
    const user = userEvent.setup();
    renderApp("/");
    await within(nav()).findByRole("link", { name: "Notifications, 1 unread" });
    unread = 3;
    await user.click(within(nav()).getByRole("link", { name: "Browse" }));
    expect(await within(nav()).findByRole("link", { name: "Notifications, 3 unread" })).toBeInTheDocument();
  });
});

describe("notifications page", () => {
  it("lists them newest first, marks the new ones, and marks all read", async () => {
    let unread = 1;
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/notifications": () => ({
        body: {
          items: [note("n2", { read: unread === 0 }), note("n1", { read: true, listing: { id: "mine-2", kind: "found", title: "Car keys" } })],
          unread,
        },
      }),
      "POST /me/notifications/read": () => {
        unread = 0;
        return { status: 204 };
      },
    });
    renderApp("/notifications");
    expect(await screen.findByRole("heading", { level: 1, name: "Notifications" })).toBeInTheDocument();
    const items = (await screen.findAllByRole("listitem")).filter((li) => li.closest(".notifications"));
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("New");
    expect(items[0]).toHaveTextContent("Waldo found a strong match for your lost item “Blue umbrella”.");
    expect(within(items[0]).getByRole("link", { name: "See its matches" })).toHaveAttribute("href", "/listings/mine-1");
    expect(items[1]).not.toHaveTextContent("New");
    expect(items[1]).toHaveTextContent("your found item “Car keys”");

    await waitFor(() => expect(headersOf(api, "POST", "/me/notifications/read")["X-CSRF-Token"]).toBe("csrf-1"));
    const post = api.mock.calls.find(([url, init]) => url === "/api/me/notifications/read" && init?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({});
    // The header catches up without leaving the page.
    expect(await within(nav()).findByRole("link", { name: "Notifications" })).toBeInTheDocument();
    expect(document.title).toBe("Notifications · Waldo");
  });

  it("does not mark anything when nothing is unread", async () => {
    const api = mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [note("n1", { read: true })], unread: 0 } } });
    renderApp("/notifications");
    await screen.findByText(/Blue umbrella/);
    expect(api.mock.calls.some(([url]) => url === "/api/me/notifications/read")).toBe(false);
  });

  it("says when there are none", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [], unread: 0 } } });
    renderApp("/notifications");
    expect(await screen.findByText(/Nothing yet/)).toBeInTheDocument();
  });

  it("explains a failed load", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { status: 500, body: {} } });
    renderApp("/notifications");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load notifications");
  });

  it("has no axe violations", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [note("n1"), note("n2", { read: true })], unread: 1 } }, "POST /me/notifications/read": { status: 204 } });
    renderApp("/notifications");
    await screen.findAllByRole("link", { name: "See its matches" });
    await screen.findByText("ok");
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
