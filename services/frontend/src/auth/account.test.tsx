import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ALICE, READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const MINE = { "GET /me/listings": { body: { items: [{ id: "l-1" }, { id: "l-2" }] } } };

function bodyOf(api: ReturnType<typeof mockApi>, method: string, path: string) {
  const call = api.mock.calls.find(([url, init]) => url === `/api${path}` && init?.method === method);
  return call ? JSON.parse(String(call[1]?.body)) : undefined;
}

function section(name: string) {
  return screen.getByRole("heading", { name }).closest("form, section") as HTMLElement;
}

async function openAccount(routes: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi({ ...READY, ...SIGNED_IN, ...MINE, ...routes });
  renderApp("/account");
  await screen.findByText("alice@example.com");
  return { api, user: userEvent.setup() };
}

describe("profile", () => {
  it("saves a new name and shows it in the header", async () => {
    const { api, user } = await openAccount({
      "PATCH /auth/me": { body: { user: { ...ALICE, display_name: "Alice Liddell" }, csrf_token: "csrf-1" } },
    });
    const form = section("Profile");
    const name = within(form).getByRole("textbox", { name: "Name" });
    expect(name).toHaveValue("Alice");
    await user.clear(name);
    await user.type(name, "  Alice Liddell ");
    await user.click(within(form).getByRole("button", { name: "Save name" }));
    expect(await within(form).findByRole("status")).toHaveTextContent("Name saved.");
    expect(bodyOf(api, "PATCH", "/auth/me")).toEqual({ display_name: "Alice Liddell" });
    expect(headersOf(api, "PATCH", "/auth/me")["X-CSRF-Token"]).toBe("csrf-1");
    expect(screen.getByRole("link", { name: "Alice Liddell" })).toBeInTheDocument();
  });

  it("needs a name", async () => {
    const { api, user } = await openAccount();
    const form = section("Profile");
    await user.clear(within(form).getByRole("textbox", { name: "Name" }));
    await user.click(within(form).getByRole("button", { name: "Save name" }));
    expect(within(form).getByText("Enter a name to show on your listings.")).toBeInTheDocument();
    expect(bodyOf(api, "PATCH", "/auth/me")).toBeUndefined();
  });
});

describe("password", () => {
  async function fill(user: ReturnType<typeof userEvent.setup>, current: string, next: string, confirm = next) {
    const form = section("Change password");
    if (current) await user.type(within(form).getByLabelText("Current password"), current);
    if (next) await user.type(within(form).getByLabelText("New password"), next);
    if (confirm) await user.type(within(form).getByLabelText("Confirm new password"), confirm);
    await user.click(within(form).getByRole("button", { name: "Change password" }));
    return form;
  }

  it("changes it and switches to the new CSRF token", async () => {
    const { api, user } = await openAccount({
      "POST /auth/password": { body: { user: ALICE, csrf_token: "csrf-2" } },
      "PATCH /auth/me": { body: { user: ALICE, csrf_token: "csrf-2" } },
    });
    const form = await fill(user, "correct horse battery", "a brand new passphrase");
    expect(await within(form).findByRole("status")).toHaveTextContent("signed out everywhere else");
    expect(bodyOf(api, "POST", "/auth/password")).toEqual({
      current_password: "correct horse battery",
      new_password: "a brand new passphrase",
    });
    // The fields are cleared after a change.
    expect(within(form).getByLabelText("New password")).toHaveValue("");
    // The next request carries the token from the new session.
    await user.click(within(section("Profile")).getByRole("button", { name: "Save name" }));
    await waitFor(() => expect(headersOf(api, "PATCH", "/auth/me")["X-CSRF-Token"]).toBe("csrf-2"));
  });

  it("checks the new password before asking the api", async () => {
    const { api, user } = await openAccount();
    const form = await fill(user, "", "short");
    expect(within(form).getByText("Enter your current password.")).toBeInTheDocument();
    expect(within(form).getByText("Use at least 10 characters.")).toBeInTheDocument();
    expect(bodyOf(api, "POST", "/auth/password")).toBeUndefined();
  });

  it("says when the two new passwords differ", async () => {
    const { api, user } = await openAccount();
    const form = await fill(user, "correct horse battery", "a brand new passphrase", "a brand new passphrasf");
    expect(within(form).getByText("The two new passwords don't match.")).toBeInTheDocument();
    expect(bodyOf(api, "POST", "/auth/password")).toBeUndefined();
  });

  it("puts a wrong current password on that field", async () => {
    const { user } = await openAccount({
      "POST /auth/password": { status: 403, body: { detail: "Your password is not correct" } },
    });
    const form = await fill(user, "not my password", "a brand new passphrase");
    const current = within(form).getByLabelText("Current password");
    await waitFor(() => expect(current).toHaveAttribute("aria-invalid", "true"));
    expect(within(form).getByText("Your password is not correct")).toBeInTheDocument();
  });

  it("explains a rate limit", async () => {
    const { user } = await openAccount({
      "POST /auth/password": { status: 429, body: { detail: "Too many attempts" }, headers: { "Retry-After": "600" } },
    });
    const form = await fill(user, "guess guess", "a brand new passphrase");
    expect(await within(form).findByRole("alert")).toHaveTextContent("Try again in 10 minutes.");
  });
});

describe("deleting the account", () => {
  it("says what will go, asks for the password, then signs out and goes home", async () => {
    const { api, user } = await openAccount({ "DELETE /auth/me": { status: 204 } });
    const zone = section("Delete account");
    expect(await within(zone).findByText(/your 2 listings and their photos/)).toBeInTheDocument();
    expect(within(zone).queryByLabelText("Your password")).not.toBeInTheDocument();

    await user.click(within(zone).getByRole("button", { name: "Delete my account…" }));
    const password = within(zone).getByLabelText("Your password");
    expect(password).toHaveFocus();
    await user.type(password, "correct horse battery");
    await user.click(within(zone).getByRole("button", { name: "Delete account permanently" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Your account and everything in it has been deleted.");
    expect(screen.getByRole("heading", { name: "Waldo" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(bodyOf(api, "DELETE", "/auth/me")).toEqual({ password: "correct horse battery" });
    expect(headersOf(api, "DELETE", "/auth/me")["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("keeps everything on a wrong password", async () => {
    const { user } = await openAccount({
      "DELETE /auth/me": { status: 403, body: { detail: "Your password is not correct" } },
    });
    const zone = section("Delete account");
    await user.click(within(zone).getByRole("button", { name: "Delete my account…" }));
    await user.type(within(zone).getByLabelText("Your password"), "nope nope");
    await user.click(within(zone).getByRole("button", { name: "Delete account permanently" }));
    expect(await within(zone).findByText("Your password is not correct")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your account" })).toBeInTheDocument();
  });

  it("can be cancelled", async () => {
    const { api, user } = await openAccount();
    const zone = section("Delete account");
    await user.click(within(zone).getByRole("button", { name: "Delete my account…" }));
    await user.click(within(zone).getByRole("button", { name: "Cancel" }));
    expect(within(zone).queryByLabelText("Your password")).not.toBeInTheDocument();
    expect(bodyOf(api, "DELETE", "/auth/me")).toBeUndefined();
  });

  it("needs the password", async () => {
    const { api, user } = await openAccount();
    const zone = section("Delete account");
    await user.click(within(zone).getByRole("button", { name: "Delete my account…" }));
    await user.click(within(zone).getByRole("button", { name: "Delete account permanently" }));
    expect(within(zone).getByText("Enter your password to confirm.")).toBeInTheDocument();
    expect(bodyOf(api, "DELETE", "/auth/me")).toBeUndefined();
  });
});
