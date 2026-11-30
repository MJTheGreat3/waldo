import { useRef, useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";

import { useFocusFirstError, usePageTitle } from "../a11y";
import { useAuth } from "../auth/AuthContext";
import { fieldErrors, formError } from "../auth/errors";
import { safeNext } from "../auth/redirect";
import Field from "../components/Field";

// Same rules as the api, checked here first for quicker feedback.
const PASSWORD_MIN = 10;
const PASSWORD_MAX = 128;
const NAME_MAX = 60;

function validate(email: string, password: string, displayName: string): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!displayName.trim()) errors.display_name = "Enter a name to show on your listings.";
  else if (displayName.trim().length > NAME_MAX) errors.display_name = `Use at most ${NAME_MAX} characters.`;
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errors.email = "Enter a valid email address.";
  if (password.length < PASSWORD_MIN) errors.password = `Use at least ${PASSWORD_MIN} characters.`;
  else if (password.length > PASSWORD_MAX) errors.password = `Use at most ${PASSWORD_MAX} characters.`;
  return errors;
}

export default function Register() {
  usePageTitle("Create account");
  const { status, register } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, fields);
  const [busy, setBusy] = useState(false);

  if (status === "signed-in") return <Navigate to={next} replace />;

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email"));
    const password = String(form.get("password"));
    const displayName = String(form.get("display_name"));
    setError(null);
    const errors = validate(email, password, displayName);
    setFields(errors);
    if (Object.keys(errors).length) {
      setError("Please check the highlighted fields.");
      return;
    }
    setBusy(true);
    try {
      await register(email, password, displayName.trim());
      navigate(next, { replace: true });
    } catch (err) {
      setError(formError(err));
      setFields(fieldErrors(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h1>Create an account</h1>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <form ref={form} onSubmit={onSubmit} noValidate>
        <Field
          label="Name"
          name="display_name"
          autoComplete="nickname"
          required
          maxLength={NAME_MAX}
          hint="Shown on your listings."
          error={fields.display_name}
        />
        <Field label="Email" name="email" type="email" autoComplete="email" required error={fields.email} />
        <Field
          label="Password"
          name="password"
          type="password"
          autoComplete="new-password"
          required
          minLength={PASSWORD_MIN}
          maxLength={PASSWORD_MAX}
          hint={`At least ${PASSWORD_MIN} characters. A few random words work well.`}
          error={fields.password}
        />
        <button type="submit" disabled={busy}>
          {busy ? "Creating account…" : "Create account"}
        </button>
      </form>
      <p>
        Already have an account? <Link to={`/login?next=${encodeURIComponent(next)}`}>Sign in</Link>
      </p>
    </section>
  );
}
