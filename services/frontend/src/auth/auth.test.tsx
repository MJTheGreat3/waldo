import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ALICE, ANONYMOUS, READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";
import { safeNext } from "./redirect";

afterEach(() => vi.unstubAllGlobals());

const SESSION = { body: { user: ALICE, csrf_token: "csrf-2" } };

describe("signing in", () => {
  it("signs in and returns to the page in ?next", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS, "POST /auth/login": SESSION });
    renderApp("/login?next=%2Faccount");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Your account" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alice" })).toBeInTheDocument();
    const body = JSON.parse(String(api.mock.calls.find(([u]) => u === "/api/auth/login")?.[1]?.body));
    expect(body).toEqual({ email: "alice@example.com", password: "correct horse battery" });
  });

  it("shows the api's message when the password is wrong", async () => {
    mockApi({
      ...READY,
      ...ANONYMOUS,
      "POST /auth/login": { status: 401, body: { detail: "Invalid email or password" } },
    });
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
  });

  it("explains rate limiting with the wait time", async () => {
    mockApi({
      ...READY,
      ...ANONYMOUS,
      "POST /auth/login": { status: 429, body: { detail: "Too many attempts" }, headers: { "Retry-After": "900" } },
    });
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "whatever password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Try again in 15 minutes.");
  });

  it("ignores a ?next that leaves the site", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "POST /auth/login": SESSION });
    renderApp("/login?next=https%3A%2F%2Fevil.example");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Waldo" })).toBeInTheDocument();
  });
});

describe("registering", () => {
  it("checks the form before calling the api", async () => {
    const api = mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/register");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Name"), "Alice");
    await user.type(screen.getByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "short");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(await screen.findByText("Use at least 10 characters.")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");
    expect(api.mock.calls.some(([u]) => u === "/api/auth/register")).toBe(false);
  });

  it("creates the account and signs in", async () => {
    mockApi({ ...READY, ...ANONYMOUS, "POST /auth/register": { status: 201, ...SESSION } });
    renderApp("/register");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Name"), "Alice");
    await user.type(screen.getByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("link", { name: "Alice" })).toBeInTheDocument();
  });

  it("says when the email is taken", async () => {
    mockApi({
      ...READY,
      ...ANONYMOUS,
      "POST /auth/register": { status: 409, body: { detail: "An account with this email already exists" } },
    });
    renderApp("/register");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Name"), "Alice");
    await user.type(screen.getByLabelText("Email"), "alice@example.com");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already exists");
  });

  it("shows field errors from the api", async () => {
    mockApi({
      ...READY,
      ...ANONYMOUS,
      "POST /auth/register": {
        status: 422,
        body: { detail: [{ loc: ["body", "email"], msg: "value is not a valid email address" }] },
      },
    });
    renderApp("/register");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Name"), "Alice");
    await user.type(screen.getByLabelText("Email"), "alice@example.co");
    await user.type(screen.getByLabelText("Password"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("value is not a valid email address")).toBeInTheDocument();
  });
});

describe("a signed-in session", () => {
  it("is restored on load and shown in the header", async () => {
    mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/");
    expect(await screen.findByRole("link", { name: "Alice" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("signs out with the CSRF token", async () => {
    const api = mockApi({ ...READY, ...SIGNED_IN, "POST /auth/logout": { status: 204 } });
    renderApp("/account");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(headersOf(api, "POST", "/auth/logout")["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("sends visitors to sign in from protected pages", async () => {
    mockApi({ ...READY, ...ANONYMOUS });
    renderApp("/account");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows the account page when signed in", async () => {
    mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/account");
    await waitFor(() => expect(screen.getByText("alice@example.com")).toBeInTheDocument());
  });
});

describe("safeNext", () => {
  it.each([
    [null, "/"],
    ["/account", "/account"],
    ["/listings?page=2", "/listings?page=2"],
    ["https://evil.example", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
    ["javascript:alert(1)", "/"],
  ])("%s -> %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });
});
