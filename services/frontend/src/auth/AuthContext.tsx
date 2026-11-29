import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { ApiError, auth, setCsrfToken, type SessionInfo, type User } from "../api";

type AuthState =
  | { status: "loading"; user: null }
  | { status: "anonymous"; user: null }
  | { status: "signed-in"; user: User };

type AuthContextValue = AuthState & {
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, displayName: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", user: null });

  const signedIn = useCallback((session: SessionInfo) => {
    setCsrfToken(session.csrf_token);
    setState({ status: "signed-in", user: session.user });
  }, []);

  const signedOut = useCallback(() => {
    setCsrfToken(null);
    setState({ status: "anonymous", user: null });
  }, []);

  // Restore an existing session (the cookie is HttpOnly, so ask the api).
  useEffect(() => {
    const controller = new AbortController();
    auth
      .me(controller.signal)
      .then(signedIn)
      .catch(() => {
        if (!controller.signal.aborted) signedOut();
      });
    return () => controller.abort();
  }, [signedIn, signedOut]);

  const value = useMemo<AuthContextValue>(
    () => ({
      ...state,
      login: async (email, password) => signedIn(await auth.login(email, password)),
      register: async (email, password, displayName) =>
        signedIn(await auth.register(email, password, displayName)),
      logout: async () => {
        try {
          await auth.logout();
        } catch (err) {
          // Already signed out on the server: fine. Anything else is real.
          if (!(err instanceof ApiError && err.status === 401)) throw err;
        }
        signedOut();
      },
    }),
    [state, signedIn, signedOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}
