import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AdminUser, AppSetting } from "../api";
import { ALICE, READY, SIGNED_IN, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const ADMIN = { "GET /auth/me": { body: { user: { ...ALICE, role: "admin" }, csrf_token: "csrf-1" } } };

const SETTINGS: AppSetting[] = [
  { key: "match_high", label: "Strong match from", help: "Notifies owners.", kind: "float", minimum: 0, maximum: 1, value: 0.75, default: 0.75, changed: false },
  { key: "match_medium", label: "Possible match from", help: "Possible band.", kind: "float", minimum: 0, maximum: 1, value: 0.6, default: 0.6, changed: false },
  { key: "max_photos_per_listing", label: "Photos per listing", help: "SRS 4.1 proposes 5.", kind: "int", minimum: 1, maximum: 10, value: 5, default: 5, changed: false },
];

const BOB: AdminUser = { id: "u-bob", email: "bob@example.com", display_name: "Bob", role: "user", status: "active" };
const body = (init: RequestInit) => JSON.parse(String(init.body ?? "{}"));
const nav = () => screen.getByRole("navigation", { name: "Main" });

describe("admin page", () => {
  it("is linked and open for admins only", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /me/notifications": { body: { items: [], unread: 0 } } });
    const { unmount } = renderApp("/admin");
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
    expect(within(nav()).queryByRole("link", { name: "Admin" })).not.toBeInTheDocument();
    unmount();
    mockApi({ ...READY, ...ADMIN, "GET /admin/settings": { body: { items: SETTINGS } } });
    renderApp("/admin");
    expect(await screen.findByRole("spinbutton", { name: "Strong match from" })).toHaveValue(0.75);
    expect(within(nav()).getByRole("link", { name: "Admin" })).toHaveAttribute("href", "/admin");
  });

  it("saves only what changed", async () => {
    let sent: unknown;
    mockApi({
      ...READY,
      ...ADMIN,
      "GET /admin/settings": { body: { items: SETTINGS } },
      "PUT /admin/settings": (init) => {
        sent = body(init);
        return { body: { items: SETTINGS.map((s) => (s.key === "match_high" ? { ...s, value: 0.8, changed: true } : s)) } };
      },
    });
    const user = userEvent.setup();
    renderApp("/admin");
    const high = await screen.findByRole("spinbutton", { name: "Strong match from" });
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await user.clear(high);
    await user.type(high, "0.8");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved 1 change.");
    expect(sent).toEqual({ values: { match_high: 0.8 } });
    expect(screen.getByText(/Default 0.75 \(changed\)/)).toBeInTheDocument();
  });

  it("puts the api's errors on the field, or at the top", async () => {
    let calls = 0;
    mockApi({
      ...READY,
      ...ADMIN,
      "GET /admin/settings": { body: { items: SETTINGS } },
      "PUT /admin/settings": () =>
        ++calls === 1
          ? { status: 422, body: { detail: [{ loc: ["body", "values", "max_photos_per_listing"], msg: "Must be between 1 and 10" }] } }
          : { status: 422, body: { detail: "Strong must be above possible, and possible above weak" } },
    });
    const user = userEvent.setup();
    renderApp("/admin");
    const photos = await screen.findByRole("spinbutton", { name: "Photos per listing" });
    await user.clear(photos);
    await user.type(photos, "50");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(photos).toHaveAccessibleDescription(/Must be between 1 and 10/));
    expect(photos).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Strong must be above possible");
  });

  it("makes a moderator and takes the role back", async () => {
    let current = BOB;
    const roles: string[] = [];
    mockApi({
      ...READY,
      ...ADMIN,
      "GET /admin/settings": { body: { items: SETTINGS } },
      "POST /admin/users/find": (init) =>
        body(init).email === "bob@example.com" ? { body: current } : { status: 404, body: { detail: "No account" } },
      "POST /admin/users/u-bob/role": (init) => {
        roles.push(body(init).role);
        current = { ...current, role: body(init).role };
        return { body: current };
      },
    });
    const user = userEvent.setup();
    renderApp("/admin");
    const search = await screen.findByRole("textbox", { name: "Find an account by email" });
    await user.type(search, "nobody@example.com");
    await user.click(screen.getByRole("button", { name: "Find" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No account with that email.");
    await user.clear(search);
    await user.type(search, "bob@example.com");
    await user.click(screen.getByRole("button", { name: "Find" }));
    expect(await screen.findByRole("heading", { level: 3, name: "Bob" })).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Make moderator" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Bob is a moderator now.");
    await user.click(screen.getByRole("button", { name: "Remove moderator role" }));
    await waitFor(() => expect(roles).toEqual(["moderator", "user"]));
    expect(screen.getByRole("button", { name: "Make moderator" })).toBeInTheDocument();
  });

  it("offers no role change for another admin", async () => {
    mockApi({
      ...READY,
      ...ADMIN,
      "GET /admin/settings": { body: { items: SETTINGS } },
      "POST /admin/users/find": { body: { ...BOB, role: "admin" } },
    });
    const user = userEvent.setup();
    renderApp("/admin");
    await user.type(await screen.findByRole("textbox", { name: "Find an account by email" }), "bob@example.com");
    await user.click(screen.getByRole("button", { name: "Find" }));
    expect(await screen.findByText("Admins' roles are changed in the database.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /moderator/ })).not.toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    mockApi({ ...READY, ...ADMIN, "GET /admin/settings": { body: { items: SETTINGS } } });
    renderApp("/admin");
    await screen.findByRole("spinbutton", { name: "Strong match from" });
    await screen.findByText("ok");
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
});
