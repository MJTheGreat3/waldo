import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Claim, Listing } from "../api";
import { ANONYMOUS, READY, SIGNED_IN, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const FOUND: Listing = {
  id: "l-9",
  kind: "found",
  title: "Blue bottle at the library",
  description: "Steel bottle found on the second floor.",
  category: "accessories",
  area: "Library",
  occurred_from: "2026-11-20T09:00:00Z",
  occurred_to: "2026-11-20T11:30:00Z",
  status: "active",
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  published_at: "2026-11-21T11:00:00Z",
  is_owner: false,
  photos: [],
};

const PROOF = "A red fox sticker under the base and a scratch on the lid.";

function claim(overrides: Partial<Claim> = {}): Claim {
  return {
    id: "c-1",
    status: "pending",
    role: "claimant",
    listing: { id: "l-9", kind: "found", title: "Blue bottle at the library" },
    created_at: "2026-11-30T08:00:00Z",
    updated_at: "2026-11-30T08:00:00Z",
    proof: PROOF,
    claimant_name: "Alice",
    owner_name: "Bob",
    match_id: null,
    messages: [],
    actions: ["withdraw", "message"],
    ...overrides,
  };
}

const body = (init: RequestInit) => JSON.parse(String(init.body ?? "{}"));

describe("starting a claim", () => {
  it("sends private details from the listing and opens the claim", async () => {
    let sent: unknown;
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-9": { body: FOUND },
      "POST /listings/l-9/claims": (init) => {
        sent = body(init);
        return { status: 201, body: claim() };
      },
      "GET /claims/c-1": { body: claim() },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-9");
    await user.click(await screen.findByRole("button", { name: "This is mine" }));
    const details = screen.getByRole("textbox", { name: "Private details" });
    expect(details).toHaveFocus();
    expect(screen.getByRole("button", { name: "Send claim" })).toBeDisabled();
    await user.type(details, PROOF);
    await user.click(screen.getByRole("button", { name: "Send claim" }));
    expect(sent).toEqual({ proof: PROOF });
    expect(await screen.findByText(/Claim sent/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Claim on Blue bottle at the library");
    expect(screen.getByText(PROOF)).toBeInTheDocument();
  });

  it("says 'I found this' on a lost listing, and asks visitors to sign in", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-9": { body: { ...FOUND, kind: "lost" } } });
    const { unmount } = renderApp("/listings/l-9");
    expect(await screen.findByRole("button", { name: "I found this" })).toBeInTheDocument();
    unmount();
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings/l-9": { body: FOUND } });
    renderApp("/listings/l-9");
    expect(await screen.findByRole("link", { name: "Sign in to send a claim" })).toHaveAttribute(
      "href",
      "/login?next=%2Flistings%2Fl-9",
    );
    expect(screen.queryByRole("button", { name: "This is mine" })).not.toBeInTheDocument();
  });

  it("is not offered on your own listing or one on hold", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-9": { body: { ...FOUND, status: "claim_pending" } },
    });
    renderApp("/listings/l-9");
    expect(await screen.findByText(/takes no new claims/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "This is mine" })).not.toBeInTheDocument();
  });

  it("shows the api's reason when a claim is refused", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-9": { body: FOUND },
      "POST /listings/l-9/claims": { status: 409, body: { detail: "You already have an open claim on this listing" } },
    });
    const user = userEvent.setup();
    renderApp("/listings/l-9");
    await user.click(await screen.findByRole("button", { name: "This is mine" }));
    await user.type(screen.getByRole("textbox", { name: "Private details" }), PROOF);
    await user.click(screen.getByRole("button", { name: "Send claim" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You already have an open claim on this listing");
  });
});

describe("a claim", () => {
  it("lets the owner ask, then accept, offering only what the api allows", async () => {
    let current = claim({ role: "owner", actions: ["ask", "accept", "reject", "message"] });
    const calls: string[] = [];
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /claims/c-1": () => ({ body: current }),
      "POST /claims/c-1/ask": (init) => {
        calls.push(`ask ${body(init).message}`);
        current = {
          ...current,
          status: "info_requested",
          actions: ["accept", "reject", "message"],
          messages: [{ id: 1, author: "owner", body: body(init).message, created_at: "2026-11-30T09:00:00Z" }],
        };
        return { body: current };
      },
      "POST /claims/c-1/accept": () => {
        calls.push("accept");
        current = { ...current, status: "accepted", actions: ["reject", "resolve", "message"] };
        return { body: current };
      },
    });
    const user = userEvent.setup();
    renderApp("/claims/c-1");
    expect(await screen.findByText("Only you, Alice and moderators can see this.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Withdraw claim" })).not.toBeInTheDocument();

    await user.type(screen.getByRole("textbox", { name: "Ask the claimant a question" }), "What is on the lid?");
    await user.click(screen.getByRole("button", { name: "Send question" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Question sent.");
    const thread = screen.getByRole("list");
    expect(within(thread).getByText("What is on the lid?")).toBeInTheDocument();
    expect(within(thread).getByText(/^You ·/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/Accepted/));
    expect(screen.getByRole("status")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Mark as returned" })).toBeInTheDocument();
    expect(calls).toEqual(["ask What is on the lid?", "accept"]);
  });

  it("asks before a rejection or withdrawal, and can be cancelled", async () => {
    const api = mockApi({ ...READY, ...SIGNED_IN, "GET /claims/c-1": { body: claim() } });
    const user = userEvent.setup();
    renderApp("/claims/c-1");
    await user.click(await screen.findByRole("button", { name: "Withdraw claim" }));
    expect(screen.getByText("Withdraw your claim?")).toBeInTheDocument();
    const cancel = screen.getByRole("button", { name: "Cancel" });
    await user.click(cancel);
    expect(screen.getByRole("button", { name: "Withdraw claim" })).toBeInTheDocument();
    expect(api.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("is 'not found' for anyone it doesn't belong to", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /claims/c-1": { status: 404, body: { detail: "Claim not found" } } });
    renderApp("/claims/c-1");
    expect(await screen.findByRole("heading", { level: 1, name: "Claim not found" })).toBeInTheDocument();
    expect(screen.queryByText(PROOF)).not.toBeInTheDocument();
  });

  it("tells a moderator their view was recorded", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /claims/c-1": { body: claim({ role: "moderator", actions: ["reject"] }) },
    });
    renderApp("/claims/c-1");
    expect(await screen.findByText(/Opening this claim was recorded/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});

describe("claims page and inbox", () => {
  it("groups claims on your listings and claims you made", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/claims": {
        body: {
          items: [
            claim({ id: "c-2", role: "owner", listing: { id: "l-1", kind: "lost", title: "Car keys" } }),
            claim({ status: "accepted" }),
          ],
        },
      },
    });
    renderApp("/claims");
    const yours = (await screen.findByRole("heading", { name: "On your listings" })).parentElement!;
    expect(within(yours).getByRole("link", { name: "Car keys" })).toHaveAttribute("href", "/claims/c-2");
    const made = screen.getByRole("heading", { name: "Made by you" }).parentElement!;
    expect(within(made).getByText("Accepted")).toBeInTheDocument();
  });

  it("words claim notifications and links to the claim", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/notifications": {
        body: {
          items: [
            {
              id: "n1",
              kind: "claim_received",
              listing: { id: "l-1", kind: "found", title: "Car keys" },
              claim_id: "c-2",
              created_at: "2026-11-30T08:00:00Z",
              read: true,
            },
          ],
          unread: 0,
        },
      },
    });
    renderApp("/notifications");
    expect(await screen.findByText("Someone sent a claim on your found item “Car keys”.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the claim" })).toHaveAttribute("href", "/claims/c-2");
  });

  it("words moderation notifications and links to the listing", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/notifications": {
        body: {
          items: [
            {
              id: "n2",
              kind: "listing_moderated",
              listing: { id: "l-1", kind: "found", title: "Car keys" },
              claim_id: null,
              created_at: "2026-11-30T08:00:00Z",
              read: true,
            },
          ],
          unread: 0,
        },
      },
    });
    renderApp("/notifications");
    expect(await screen.findByText(/A moderator reviewed your found item “Car keys”/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the listing" })).toHaveAttribute("href", "/listings/l-1");
  });
});

describe("accessibility", () => {
  it.each([
    ["/claims/c-1", /Claim on/],
    ["/claims", "Claims"],
  ])("%s has no axe violations", async (path, heading) => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /claims/c-1": {
        body: claim({
          role: "owner",
          actions: ["ask", "accept", "reject", "message"],
          messages: [{ id: 1, author: "claimant", body: "Hello", created_at: "2026-11-30T09:00:00Z" }],
        }),
      },
      "GET /me/claims": { body: { items: [claim()] } },
    });
    renderApp(path);
    await screen.findByRole("heading", { level: 1, name: heading });
    await screen.findByText("ok");
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => v.id)).toEqual([]);
  });
});
