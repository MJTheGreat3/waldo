import { useState } from "react";
import { NavLink, useNavigate } from "react-router";

import { useAuth } from "../auth/AuthContext";

export default function UserMenu() {
  const { status, user, logout } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState(false);

  if (status === "loading") return null;
  if (status === "anonymous") {
    return (
      <div className="user-menu">
        <NavLink to="/login">Sign in</NavLink>
        <NavLink to="/register">Create account</NavLink>
      </div>
    );
  }

  async function onLogout() {
    setError(false);
    try {
      await logout();
      navigate("/", { replace: true });
    } catch {
      setError(true);
    }
  }

  return (
    <div className="user-menu">
      <NavLink to="/account">{user.display_name}</NavLink>
      <button type="button" className="link" onClick={onLogout}>
        Sign out
      </button>
      {error && (
        <span role="alert" className="error">
          Could not sign out. Try again.
        </span>
      )}
    </div>
  );
}
