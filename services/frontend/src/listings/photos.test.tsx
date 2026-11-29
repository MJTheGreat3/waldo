import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Listing, Photo } from "../api";
import { ALICE, ANONYMOUS, READY, SIGNED_IN, headersOf, mockApi, renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const photo = (n: number): Photo => ({
  id: `p-${n}`,
  width: 800,
  height: 600,
  url: `/photos/p-${n}`,
  thumb_url: `/photos/p-${n}/thumb`,
});

const DRAFT: Listing = {
  id: "l-1",
  owner_id: ALICE.id,
  kind: "lost",
  title: "Blue umbrella",
  description: "Folding umbrella with a wooden handle.",
  category: "accessories",
  area: "Library 2nd floor",
  occurred_from: "2026-11-20T09:00:00Z",
  occurred_to: "2026-11-20T11:30:00Z",
  status: "draft",
  created_at: "2026-11-21T10:00:00Z",
  updated_at: "2026-11-21T10:00:00Z",
  published_at: null,
  is_owner: true,
  photos: [],
};
const ACTIVE: Listing = { ...DRAFT, status: "active", published_at: "2026-11-21T11:00:00Z" };

const jpeg = (name: string, bytes = 1000) => new File([new Uint8Array(bytes)], name, { type: "image/jpeg" });

/** The files sent to the upload endpoint, in order. */
function uploadedNames(api: ReturnType<typeof mockApi>, listingId = "l-1") {
  return api.mock.calls
    .filter(([url, init]) => url === `/api/listings/${listingId}/photos` && init?.method === "POST")
    .map(([, init]) => ((init?.body as FormData).get("file") as File).name);
}

/** Answers each upload with the next photo id. */
function uploads(start = 1) {
  let n = start;
  return () => ({ status: 201, body: photo(n++) });
}

async function fillForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByLabelText("Title"), "Blue umbrella");
  await user.type(screen.getByLabelText("Description"), "Folding umbrella with a wooden handle.");
  await user.type(screen.getByLabelText("Where"), "Library 2nd floor");
  fireEvent.change(screen.getByLabelText("Earliest time"), { target: { value: "2026-11-20T09:00" } });
  fireEvent.change(screen.getByLabelText("Latest time"), { target: { value: "2026-11-20T11:30" } });
}

describe("choosing photos for a new listing", () => {
  it("previews them, lets one be removed and uploads the rest after saving", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "POST /listings": { status: 201, body: DRAFT },
      "POST /listings/l-1/photos": uploads(),
      "GET /listings/l-1": { body: { ...DRAFT, photos: [photo(1), photo(2)] } },
    });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await fillForm(user);
    await user.upload(screen.getByLabelText("Choose photos"), [jpeg("front.jpg"), jpeg("blurry.jpg"), jpeg("tag.jpg")]);

    expect(screen.getByAltText("Selected photo 1: front.jpg")).toHaveAttribute("src", expect.stringMatching(/^blob:/));
    await user.click(screen.getByRole("button", { name: "Remove blurry.jpg" }));
    expect(screen.queryByAltText(/blurry.jpg/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save draft" }));

    expect(await screen.findByRole("heading", { name: "Blue umbrella" })).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Saved as a draft.");
    expect(uploadedNames(api)).toEqual(["front.jpg", "tag.jpg"]);
    expect(headersOf(api, "POST", "/listings/l-1/photos")["X-CSRF-Token"]).toBe("csrf-1");
    // The browser sets the multipart boundary itself.
    expect(headersOf(api, "POST", "/listings/l-1/photos")["Content-Type"]).toBeUndefined();
  });

  it("explains which files can't be used", async () => {
    mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/listings/new");
    // Let files through that the picker's accept list would hide, as some browsers do.
    const user = userEvent.setup({ applyAccept: false });
    const input = await screen.findByLabelText("Choose photos");
    await user.upload(input, [
      new File(["GIF89a"], "anim.gif", { type: "image/gif" }),
      jpeg("huge.jpg", 5 * 1024 * 1024 + 1),
      jpeg("ok.jpg"),
    ]);

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("anim.gif: Use a JPEG, PNG or WebP photo.");
    expect(alert).toHaveTextContent("huge.jpg: Use a photo under 5 MB.");
    expect(screen.getByAltText("Selected photo 1: ok.jpg")).toBeInTheDocument();
  });

  it("stops at five photos", async () => {
    mockApi({ ...READY, ...SIGNED_IN });
    renderApp("/listings/new");
    const user = userEvent.setup();
    const names = ["1", "2", "3", "4", "5", "6"].map((n) => jpeg(`${n}.jpg`));
    await user.upload(await screen.findByLabelText("Choose photos"), names);

    expect(screen.getAllByAltText(/^Selected photo/)).toHaveLength(5);
    expect(screen.getByRole("alert")).toHaveTextContent("6.jpg: A listing can have at most 5 photos.");
    expect(screen.queryByLabelText(/photos$/)).not.toBeInTheDocument();
    expect(screen.getByText("That's the most a listing can have.")).toBeInTheDocument();
  });

  it("keeps the draft and reports photos the api refused", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "POST /listings": { status: 201, body: DRAFT },
      "POST /listings/l-1/photos": { status: 422, body: { detail: "The image file is damaged or incomplete." } },
      "GET /listings/l-1": { body: DRAFT },
    });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await fillForm(user);
    await user.upload(screen.getByLabelText("Choose photos"), jpeg("broken.jpg"));
    await user.click(screen.getByRole("button", { name: "Save draft" }));

    expect(await screen.findByText("Saved as a draft.")).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("This photo wasn't added:");
    expect(within(alert).getByRole("listitem")).toHaveTextContent("broken.jpg: The image file is damaged or incomplete.");
    expect(screen.getByLabelText("Add a photo")).toBeInTheDocument();
  });

  it("stops uploading once rate limited", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "POST /listings": { status: 201, body: DRAFT },
      "POST /listings/l-1/photos": { status: 429, body: { detail: "Too many uploads." }, headers: { "Retry-After": "120" } },
      "GET /listings/l-1": { body: DRAFT },
    });
    renderApp("/listings/new");
    const user = userEvent.setup();
    await fillForm(user);
    await user.upload(screen.getByLabelText("Choose photos"), [jpeg("a.jpg"), jpeg("b.jpg")]);
    await user.click(screen.getByRole("button", { name: "Save draft" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("a.jpg: Too many attempts. Try again in 2 minutes.");
    expect(alert).toHaveTextContent("b.jpg: Not uploaded.");
    expect(uploadedNames(api)).toEqual(["a.jpg"]);
  });
});

describe("managing photos on a listing", () => {
  it("won't publish a draft without a photo until one is added", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: DRAFT },
      "POST /listings/l-1/photos": uploads(),
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    const publish = await screen.findByRole("button", { name: "Publish" });
    expect(publish).toBeDisabled();
    expect(publish).toHaveAccessibleDescription("Add a photo below to publish.");
    expect(screen.getByRole("heading", { name: /Photos/ })).toHaveTextContent("0 of 5");

    await user.upload(screen.getByLabelText("Add a photo"), jpeg("front.jpg"));
    expect(await screen.findByAltText("Photo 1")).toHaveAttribute("src", "/api/photos/p-1/thumb");
    expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled();
    expect(screen.getByRole("img", { name: "Blue umbrella" })).toHaveAttribute("src", "/api/photos/p-1");
    expect(uploadedNames(api)).toEqual(["front.jpg"]);
  });

  it("removes a photo", async () => {
    const api = mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: { ...ACTIVE, photos: [photo(1), photo(2)] } },
      "DELETE /listings/l-1/photos/p-1": { status: 204 },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Remove photo 1" }));

    await waitFor(() => expect(screen.getAllByAltText(/^Photo \d$/)).toHaveLength(1));
    expect(screen.getByAltText("Photo 1")).toHaveAttribute("src", "/api/photos/p-2/thumb");
    expect(headersOf(api, "DELETE", "/listings/l-1/photos/p-1")["X-CSRF-Token"]).toBe("csrf-1");
    // Now the last photo of a published listing: it has to stay.
    expect(screen.getByRole("button", { name: "Remove photo 1" })).toBeDisabled();
    expect(screen.getByText(/A published listing needs at least one photo/)).toBeInTheDocument();
  });

  it("shows the api's reason when a removal is refused", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /listings/l-1": { body: { ...DRAFT, photos: [photo(1)] } },
      "DELETE /listings/l-1/photos/p-1": { status: 503, body: { detail: "Photo storage is unavailable. Try again shortly." } },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Remove photo 1" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Photo storage is unavailable.");
    expect(screen.getByAltText("Photo 1")).toBeInTheDocument();
  });

  it("offers no photo controls once a listing is closed", async () => {
    mockApi({ ...READY, ...SIGNED_IN, "GET /listings/l-1": { body: { ...ACTIVE, status: "closed", photos: [photo(1)] } } });
    renderApp("/listings/l-1");
    expect(await screen.findByRole("img", { name: "Blue umbrella" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Photos/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
  });
});

describe("viewing photos", () => {
  it("shows visitors a gallery to flip through, without owner controls", async () => {
    mockApi({
      ...READY,
      ...ANONYMOUS,
      "GET /listings/l-1": { body: { ...ACTIVE, is_owner: false, photos: [photo(1), photo(2), photo(3)] } },
    });
    renderApp("/listings/l-1");
    const user = userEvent.setup();
    const main = await screen.findByRole("img", { name: "Blue umbrella, photo 1 of 3" });
    expect(main).toHaveAttribute("src", "/api/photos/p-1");
    const thumbs = within(screen.getByRole("list", { name: "Photos" }));
    expect(thumbs.getByRole("button", { name: "Show photo 1" })).toHaveAttribute("aria-pressed", "true");

    await user.click(thumbs.getByRole("button", { name: "Show photo 3" }));
    expect(screen.getByRole("img", { name: "Blue umbrella, photo 3 of 3" })).toHaveAttribute("src", "/api/photos/p-3");
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Add/)).not.toBeInTheDocument();
  });

  it("shows a thumbnail in my listings", async () => {
    mockApi({
      ...READY,
      ...SIGNED_IN,
      "GET /me/listings": { body: { items: [{ ...ACTIVE, photos: [photo(4)] }, { ...DRAFT, id: "l-2", title: "Keys" }] } },
    });
    const { container } = renderApp("/me/listings");
    const items = await screen.findAllByRole("listitem");
    expect(items[0].querySelector("img")).toHaveAttribute("src", "/api/photos/p-4/thumb");
    expect(items[1].querySelector("img")).toBeNull();
    // Decorative: the link next to it already names the listing.
    expect(container.querySelector("img.thumb")).toHaveAttribute("alt", "");
  });
});
