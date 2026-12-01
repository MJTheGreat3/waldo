import type { ReactNode } from "react";

import { useAuth } from "../auth/AuthContext";
import RequireAuth from "../auth/RequireAuth";
import NotFound from "../pages/NotFound";
import { isModerator } from "./text";

/** Moderator pages look like any missing page to everyone else, as the api's 404s do. */
export default function RequireModerator({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return <RequireAuth>{isModerator(user?.role) ? children : <NotFound />}</RequireAuth>;
}
