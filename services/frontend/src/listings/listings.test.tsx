import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Listing } from "../api";
import { ALICE, ANONYMOUS, READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const FROM = "2026-11-20T09:00";
const TO = "2026-11-20T11:30";

const PHOTO = { id: "p-1", width: 800, height: 600, url: "/photos/p-1", thumb_url: "/photos/p-1/thumb" };

const DRAFT: Listing = {
  id: "l-1",
  photos: [PHOTO],
  owner_id: ALICE.id,
  kind: "lost",
  title: "Blue umbrella",
  description: "Folding umbrella with a wooden handle.",
  category: "accessories",
  area: "Library 2nd floor",
  occurred_from: new Date(FROM).toISOString(),
  occurred_to: new Date(TO).toISOString(),
  status: "draft",
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  published_at: null,
  is_owner: true,
};

const ACTIVE: Listing = { ...DRAFT, status: "active", published_at: "2026-11-21T11:00:00Z" };

function bodyOf(api: ReturnType<typeof mockApi>, method: string, path: string) {
  const call = api.mock.calls.find(([url, init]) => url === `/api${path}` && init?.method === method);
  return call ? JSON.parse(String(call[1]?.body)) : undefined;
}

// user-event can't type into datetime-local inputs in jsdom, so set them directly.
function setDate(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

async function fillForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText("Title"), "Blue umbrella");
  await user.selectOptions(screen.getByLabelText("Category"), "accessories");
  await user.type(screen.getByLabelText("Description"), "Folding umbrella with a wooden handle.");
  await user.type(screen.getByLabelText("Where"), "Library 2nd floor");
  setDate("Earliest time", FROM);
  setDate("Latest time", TO);
}

describe("creating a listing", () => {
  it("saves a draft with timezone-aware dates and opens it", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "POST /listings": { status: 201, body: { ...DRAFT, kind: "found" } },
      "GET /listings/l-1": { body: { ...DRAFT, kind: "found" } },
    });
    renderApp("/listings/new?kind=found");
    const user = userEvent.setup();
    expect(await screen.findByLabelText("I found something")).toBeChecked();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Save draft" }));

    expect(await screen.findByRole("heading", { name: "Blue umbrella" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Saved as a draft.");
    expect(screen.getByRole("button", { name: "Publish" })).toBeInTheDocument();
    expect(bodyOf(api, "POST", "/listings")).toEqual({
      kind: "found",
      title: "Blue umbrella",
      description: "Folding umbrella with a wooden handle.",
      category: "accessories",
      area: "Library 2nd floor",
      occurred_from: new Date(FROM).toISOString(),
      occurred_to: new Date(TO).toISOString(),
    });
    expect(headersOf(api, "POST", "/listings")["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("checks the fields before sending anything", async () => {
    const api = mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Title"), "x");
    await user.type(screen.getByLabelText("Description"), "short");
    setDate("Earliest time", TO);
    setDate("Latest time", FROM);
    await user.click(screen.getByRole("button", { name: "Save draft" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Please check the highlighted fields.");
    expect(screen.getByLabelText("Title")).toHaveAccessibleDescription(/at least 2 characters/);
    expect(screen.getByLabelText("Description")).toHaveAccessibleDescription(/at least 10 characters/);
    expect(screen.getByLabelText("Where")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Latest time")).toHaveAccessibleDescription(/after the earliest time/);
    expect(api.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("rejects a time in the future", async () => {
    mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await fillForm(user);
    setDate("Latest time", "2999-01-01T00:00");
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(screen.getByLabelText("Latest time")).toHaveAccessibleDescription(/can't be in the future/);
  });

  it("shows the api's own message for errors not tied to one field", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "POST /listings": {
        status: 422,
        body: { detail: [{ loc: ["body"], msg: "Value error, The date cannot be in the future" }] },
      },
    });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^The date cannot be in the future$/);
  });

  it("sends signed-out visitors to sign in first", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/listings/new?kind=lost");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});

describe("viewing a listing", () => {
  it("lets the owner publish a draft", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: DRAFT },
      "POST /listings/l-1/publish": { body: ACTIVE },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    expect(await screen.findByText(/Only you can see this draft/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Publish" }));

    expect(await screen.findByText("Published", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Publish" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Only you can see this draft/)).not.toBeInTheDocument();
    expect(headersOf(api, "POST", "/listings/l-1/publish")["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("asks before withdrawing, then hides the owner actions", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: ACTIVE },
      "POST /listings/l-1/withdraw": { body: { ...ACTIVE, status: "closed" } },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Withdraw" }));
    await user.click(screen.getByRole("button", { name: "Keep it" }));
    expect(api.mock.calls.some(([url]) => url === "/api/listings/l-1/withdraw")).toBe(false);

    await user.click(screen.getByRole("button", { name: "Withdraw" }));
    await user.click(screen.getByRole("button", { name: "Yes, withdraw" }));
    expect(await screen.findByText("Closed", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.getByText(/You withdrew this listing/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("shows the api's message when an action is refused", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: DRAFT },
      "POST /listings/l-1/publish": { status: 409, body: { detail: "Cannot publish a listing that is active" } },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Publish" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot publish a listing that is active");
  });

  it("shows a published listing to visitors without owner actions", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings/l-1": { body: { ...ACTIVE, is_owner: false } } });
    renderApp("/listings/l-1");
    expect(await screen.findByRole("heading", { name: "Blue umbrella" })).toBeInTheDocument();
    expect(screen.getByText("Library 2nd floor")).toBeInTheDocument();
    expect(screen.getByText("Lost", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("says when a listing doesn't exist or isn't visible", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "GET /listings/nope": { status: 404, body: { detail: "Listing not found" } } });
    renderApp("/listings/nope");
    expect(await screen.findByRole("heading", { name: "Listing not found" })).toBeInTheDocument();
  });
});

describe("editing a listing", () => {
  it("sends only the fields that changed", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: DRAFT },
      "PATCH /listings/l-1": { body: { ...DRAFT, title: "Blue folding umbrella" } },
    });
    renderApp("/listings/l-1/edit");
    const user = userEvent.setup();
    const title = await screen.findByLabelText("Title");
    expect(screen.getByLabelText("Latest time")).toHaveValue(TO);
    expect(screen.queryByLabelText("I lost something")).not.toBeInTheDocument();
    await user.clear(title);
    await user.type(title, "Blue folding umbrella");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("button", { name: "Publish" })).toBeInTheDocument();
    expect(bodyOf(api, "PATCH", "/listings/l-1")).toEqual({ title: "Blue folding umbrella" });
  });

  it("won't edit a listing that is no longer editable", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-1": { body: { ...ACTIVE, status: "resolved" } } });
    renderApp("/listings/l-1/edit");
    expect(await screen.findByRole("alert")).toHaveTextContent("A listing that is resolved can't be edited.");
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });

  it("treats someone else's listing as missing", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-1": { body: { ...ACTIVE, is_owner: false } } });
    renderApp("/listings/l-1/edit");
    expect(await screen.findByRole("heading", { name: "Listing not found" })).toBeInTheDocument();
  });
});

describe("my listings", () => {
  it("lists the owner's listings with their status", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/listings": { body: { items: [DRAFT, { ...ACTIVE, id: "l-2", title: "Student ID card" }] } },
    });
    renderApp("/me/listings");
    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByRole("link", { name: "Blue umbrella" })).toHaveAttribute("href", "/listings/l-1");
    expect(within(items[0]).getByText("Draft")).toBeInTheDocument();
    expect(within(items[1]).getByText("Published")).toBeInTheDocument();
  });

  it("points to the form when there's nothing yet", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/listings": { body: { items: [] } } });
    renderApp("/me/listings");
    expect(await screen.findByRole("link", { name: "Report something you lost" })).toHaveAttribute(
      "href",
      "/listings/new?kind=lost",
    );
  });

  it("is linked from the nav only when signed in", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/listings": { body: { items: [] } } });
    renderApp("/");
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(await within(nav).findByRole("link", { name: "My listings" })).toBeInTheDocument();
  });
});
