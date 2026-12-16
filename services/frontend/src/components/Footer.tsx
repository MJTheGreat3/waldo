import { useEffect, useState } from "react";

import { getReadiness } from "../api";

export const VERSION = import.meta.env.VITE_APP_VERSION ?? "dev";

type ApiState = "checking" | "ok" | "unavailable";

export default function Footer() {
  const [api, setApi] = useState<ApiState>("checking");

  useEffect(() => {
    const controller = new AbortController();
    getReadiness(controller.signal)
      .then((r) => setApi(r.status === "ok" ? "ok" : "unavailable"))
      .catch(() => {
        if (!controller.signal.aborted) setApi("unavailable");
      });
    return () => controller.abort();
  }, []);

  return (
    <footer className="footer">
      <span>Waldo · Lost &amp; Found · Matched by photo</span>
      <span>
        Version: <span data-testid="version">{VERSION}</span>
      </span>
      <span>
        API: <span data-testid="api-status">{api}</span>
      </span>
    </footer>
  );
}
