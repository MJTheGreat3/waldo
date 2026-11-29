import { useEffect, useState } from "react";

import { ApiError, listings, type Listing } from "../api";

export type ListingState =
  | { status: "loading" }
  | { status: "missing" }
  | { status: "error" }
  | { status: "ready"; listing: Listing };

/** Loads one listing; `setListing` replaces it after an edit or status change. */
export function useListing(id: string) {
  const [state, setState] = useState<ListingState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    listings
      .get(id, controller.signal)
      .then((listing) => setState({ status: "ready", listing }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        // 404 covers both "no such listing" and "not yours to see".
        setState({ status: err instanceof ApiError && (err.status === 404 || err.status === 422) ? "missing" : "error" });
      });
    return () => controller.abort();
  }, [id]);

  return { state, setListing: (listing: Listing) => setState({ status: "ready", listing }) };
}
