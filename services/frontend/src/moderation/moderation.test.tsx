import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuditEvent, Listing, QueueItem } from "../api";
import { ALICE, ANONYMOUS, READY, SIGNED_IN, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const MODERATOR = { "GET /auth/me": { body: { user: { ...ALICE, role: "moderator" }, csrf_token: "csrf-1" } } };

const LISTING: Listing = {
  id: "l-9",
  kind: "found",
  title: "Phone by the canteen",
  description: "Black phone with a cracked case.",
  category: "electronics",
  area: "Canteen",
  occurred_from: "2026-11-20T09:00:00Z",
  occurred_to: "2026-11-20T11:30:00Z",
  status: "active",
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  published_at: "2026-11-21T11:00:00Z",
  is_owner: false,
  photos: [],
};

const ITEM: QueueItem = {
  listing: LISTING,
  owner: { id: "u-bob", display_name: "Bob", status: "active", role: "user" },
  reports: [
    { id: "r1", reason: "suspicious", details: "Asks for a fee to return it", created_at: "2026-11-30T08:00:00Z" },
    { id: "r2", reason: "duplicate", details: null, created_at: "2026-11-30T09:00:00Z" },
  ],
};

const body = (init: RequestInit) => JSON.parse(String(init.body ?? "{}"));
const nav = () => screen.getByRole("navigation", { name: "Main" });

describe("reporting a listing", () => {
  it("sends the reason and details and thanks the reporter", async () => {
    let sent: unknown;
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-9": { body: LISTING },
      "POST /listings/l-9/reports": (init) => {
        sent = body(init);
        return { status: 201, body: { id: "r9", reason: "inappropriate", details: "Rude", created_at: "" } };
      },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-9");
    await user.click(await screen.findByRole("button", { name: "Report this listing" }));
    const reason = screen.getByRole("combobox", { name: "What is wrong?" });
    expect(reason).toHaveFocus();
    await user.selectOptions(reason, "inappropriate");
    await user.type(screen.getByRole("textbox", { name: "Details (optional)" }), "Rude");
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByRole("status")).toHaveTextContent("A moderator will look at this listing");
    expect(screen.getByRole("status")).toHaveFocus();
    expect(sent).toEqual({ reason: "inappropriate", details: "Rude" });
  });

  it("shows the api's reason when a report is refused", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-9": { body: LISTING },
      "POST /listings/l-9/reports": { status: 409, body: { detail: "You already reported this listing" } },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-9");
    await user.click(await screen.findByRole("button", { name: "Report this listing" }));
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You already reported this listing");
  });

  it("is not offered to visitors or on your own listing", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings/l-9": { body: LISTING } });
    const { unmount } = renderApp("/listings/l-9");
    await screen.findByRole("heading", { level: 1, name: LISTING.title });
    expect(screen.queryByRole("button", { name: "Report this listing" })).not.toBeInTheDocument();
    unmount();
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-9": { body: { ...LISTING, is_owner: true } }, "GET /me/claims": { body: { items: [] } } });
    renderApp("/listings/l-9");
    await screen.findByRole("heading", { level: 1, name: LISTING.title });
    expect(screen.queryByRole("button", { name: "Report this listing" })).not.toBeInTheDocument();
  });
});

describe("moderator pages", () => {
  it("are linked and open for moderators only", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [], unread: 0 } } });
    const { unmount } = renderApp("/moderation");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(within(nav()).queryByRole("link", { name: "Moderation" })).not.toBeInTheDocument();
    unmount();
    mockApi({ ...READY, ...MODERATOR, "GET /moderation/reports": { body: { items: [] } } });
    renderApp("/moderation");
    expect(await screen.findByText("No open reports. Nothing to review.")).toBeInTheDocument();
    expect(within(nav()).getByRole("link", { name: "Moderation" })).toHaveAttribute("href", "/moderation");
  });

  it("show the queue and hide a listing from it", async () => {
    let hidden: unknown;
    mockApi({
      ...READY,
      ...MODERATOR,
      "GET /moderation/reports": { body: { items: [ITEM] } },
      "POST /moderation/listings/l-9/hide": (init) => {
        hidden = body(init);
        return { body: { ...LISTING, status: "hidden" } };
      },
    });
    const user = userEvent.setup();
    renderApp("/moderation");
    const card = (await screen.findByRole("heading", { level: 2, name: LISTING.title })).closest("li")!;
    expect(within(card).getByText("Suspicious or a scam")).toBeInTheDocument();
    expect(within(card).getByText("Asks for a fee to return it")).toBeInTheDocument();
    expect(within(card).getByRole("list", { name: "2 open reports" })).toBeInTheDocument();
    await user.type(within(card).getByRole("textbox", { name: /Note/ }), "Fee scam");
    await user.click(within(card).getByRole("button", { name: "Hide listing" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Hid “Phone by the canteen”.");
    expect(screen.getByRole("status")).toHaveFocus();
    expect(screen.queryByRole("heading", { level: 2, name: LISTING.title })).not.toBeInTheDocument();
    expect(hidden).toEqual({ note: "Fee scam" });
  });

  it("suspend and reinstate the owner, but never another moderator", async () => {
    const calls: string[] = [];
    mockApi({
      ...READY,
      ...MODERATOR,
      "GET /moderation/reports": {
        body: {
          items: [
            ITEM,
            { ...ITEM, listing: { ...LISTING, id: "l-2", title: "Keys" }, owner: { ...ITEM.owner, id: "u-m", role: "moderator" } },
          ],
        },
      },
      "POST /moderation/users/u-bob/suspend": () => (calls.push("suspend"), { status: 204 }),
      "POST /moderation/users/u-bob/reinstate": () => (calls.push("reinstate"), { status: 204 }),
    });
    const user = userEvent.setup();
    renderApp("/moderation");
    const card = (await screen.findByRole("heading", { level: 2, name: LISTING.title })).closest("li")!;
    await user.click(within(card).getByRole("button", { name: "Suspend owner" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Suspended Bob.");
    expect(within(card).getByText("Suspended")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Reinstate owner" }));
    await waitFor(() => expect(calls).toEqual(["suspend", "reinstate"]));
    const keys = screen.getByRole("heading", { level: 2, name: "Keys" }).closest("li")!;
    expect(within(keys).queryByRole("button", { name: /owner/ })).not.toBeInTheDocument();
  });

  it("let a moderator restore or remove a hidden listing from its page", async () => {
    let current: Listing = { ...LISTING, status: "hidden" };
    const calls: string[] = [];
    mockApi({
      ...READY,
      ...MODERATOR,
      "GET /listings/l-9": () => ({ body: current }),
      "POST /moderation/listings/l-9/remove": () => {
        calls.push("remove");
        current = { ...current, status: "removed" };
        return { body: current };
      },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-9");
    expect(await screen.findByText(/Hidden by a moderator/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restore listing" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remove listing" }));
    expect(calls).toEqual([]); // asks first
    await user.click(screen.getByRole("button", { name: "Yes, remove" }));
    expect(await screen.findByText("Removed for good.")).toBeInTheDocument();
    expect(screen.getByText("This listing was removed. Removal is final.")).toBeInTheDocument();
    expect(calls).toEqual(["remove"]);
  });

  it("show the audit trail in words, with links to what was acted on", async () => {
    const events: AuditEvent[] = [
      {
        id: 2,
        actor: "Mod",
        action: "listing.hide",
        target_type: "listing",
        target_id: "l-9",
        details: { from: "active", to: "hidden", reports: 2, note: "Fee scam" },
        created_at: "2026-11-30T10:00:00Z",
      },
      {
        id: 1,
        actor: "deleted user",
        action: "claim.accept",
        target_type: "claim",
        target_id: "c-1",
        details: { role: "owner", from: "pending", to: "accepted" },
        created_at: "2026-11-30T09:00:00Z",
      },
    ];
    mockApi({ ...READY, ...MODERATOR, "GET /moderation/audit": { body: { items: events } } });
    renderApp("/moderation/audit");
    const rows = within(await screen.findByRole("table")).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("Hid a listing");
    expect(rows[1]).toHaveTextContent("active → hidden · 2 reports closed · “Fee scam”");
    expect(within(rows[1]).getByRole("link", { name: "Listing" })).toHaveAttribute("href", "/listings/l-9");
    expect(rows[2]).toHaveTextContent("deleted user");
    expect(within(rows[2]).getByRole("link", { name: "Claim" })).toHaveAttribute("href", "/claims/c-1");
  });
});

describe("accessibility", () => {
  it.each([
    ["/moderation", "Moderation"],
    ["/moderation/audit", "Audit trail"],
    ["/listings/l-9", LISTING.title],
  ])("%s has no axe violations", async (path, heading) => {
    mockApi({
      ...READY,
      ...MODERATOR,
      "GET /moderation/reports": { body: { items: [ITEM] } },
      "GET /moderation/audit": {
        body: {
          items: [
            { id: 1, actor: "Mod", action: "report.dismiss", target_type: "listing", target_id: "l-9", details: { reports: 1 }, created_at: "2026-11-30T10:00:00Z" },
          ],
        },
      },
      "GET /listings/l-9": { body: LISTING },
    });
    renderApp(path);
    await screen.findByRole("heading", { level: 1, name: heading });
    await screen.findByText("ok");
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
});
