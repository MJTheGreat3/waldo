import type { ReactNode } from "react";

import { useAuth } from "../auth/AuthContext";
import RequireAuth from "../auth/RequireAuth";
import NotFound from "../pages/NotFound";

export const isAdmin = (role: string | undefined) => role === "admin";

/** The admin page looks like any missing page to everyone else, as the api's 404s do. */
export default function RequireAdmin({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return <RequireAuth>{isAdmin(user?.role) ? children : <NotFound />}</RequireAuth>;
}
