import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { useFocusFirstError, useFocusOnChange, usePageTitle } from "../a11y";
import { ApiError, listings } from "../api";
import { useAuth } from "../auth/AuthContext";
import { fieldErrors, formError } from "../auth/errors";
import Field from "../components/Field";

// Same rules as the api, checked here first for quicker feedback.
const PASSWORD_MIN = 10;
const PASSWORD_MAX = 128;
const NAME_MAX = 60;

export default function Account() {
  usePageTitle("Your account");
  const { user } = useAuth();
  if (!user) return null;
  return (
    <section className="card account">
      <h1>Your account</h1>
      <dl className="details">
        <dt>Email</dt>
        <dd>{user.email}</dd>
      </dl>
      <ProfileForm displayName={user.display_name} />
      <PasswordForm />
      <DeleteAccount />
    </section>
  );
}

/** One form's state: busy, a message at the top, and per-field errors, the first of which gets focus. */
function useFormState() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, fields);
  return { form, busy, setBusy, error, setError, done, setDone, fields, setFields };
}

function FormMessages({ error, done }: { error: string | null; done: string | null }) {
  return (
    <>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <p role="status" className="hint">
        {done}
      </p>
    </>
  );
}

function ProfileForm({ displayName }: { displayName: string }) {
  const { updateProfile } = useAuth();
  const f = useFormState();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = String(new FormData(event.currentTarget).get("display_name")).trim();
    f.setError(null);
    f.setDone(null);
    if (!name || name.length > NAME_MAX) {
      f.setFields({ display_name: name ? `Use at most ${NAME_MAX} characters.` : "Enter a name to show on your listings." });
      return;
    }
    f.setFields({});
    f.setBusy(true);
    try {
      await updateProfile(name);
      f.setDone("Name saved.");
    } catch (err) {
      f.setError(formError(err));
      f.setFields(fieldErrors(err));
    } finally {
      f.setBusy(false);
    }
  }

  return (
    <form ref={f.form} onSubmit={onSubmit} noValidate aria-labelledby="profile-title">
      <h2 id="profile-title">Profile</h2>
      <FormMessages error={f.error} done={f.done} />
      <Field
        label="Name"
        name="display_name"
        autoComplete="nickname"
        defaultValue={displayName}
        maxLength={NAME_MAX}
        required
        hint="Shown on your listings."
        error={f.fields.display_name}
      />
      <button type="submit" disabled={f.busy}>
        {f.busy ? "Saving…" : "Save name"}
      </button>
    </form>
  );
}

function PasswordForm() {
  const { changePassword } = useAuth();
  const f = useFormState();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const current = String(data.get("current_password"));
    const next = String(data.get("new_password"));
    const confirm = String(data.get("confirm_password"));
    f.setError(null);
    f.setDone(null);
    const errors: Record<string, string> = {};
    if (!current) errors.current_password = "Enter your current password.";
    if (next.length < PASSWORD_MIN) errors.new_password = `Use at least ${PASSWORD_MIN} characters.`;
    else if (next.length > PASSWORD_MAX) errors.new_password = `Use at most ${PASSWORD_MAX} characters.`;
    else if (next === current) errors.new_password = "Choose a password different from the current one.";
    if (!errors.new_password && confirm !== next) errors.confirm_password = "The two new passwords don't match.";
    f.setFields(errors);
    if (Object.keys(errors).length) return;
    f.setBusy(true);
    try {
      await changePassword(current, next);
      form.reset();
      f.setDone("Password changed. You've been signed out everywhere else.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) f.setFields({ current_password: err.message });
      else {
        f.setError(formError(err));
        f.setFields(fieldErrors(err));
      }
    } finally {
      f.setBusy(false);
    }
  }

  return (
    <form ref={f.form} onSubmit={onSubmit} noValidate aria-labelledby="password-title">
      <h2 id="password-title">Change password</h2>
      <FormMessages error={f.error} done={f.done} />
      <Field label="Current password" name="current_password" type="password" autoComplete="current-password" required error={f.fields.current_password} />
      <Field
        label="New password"
        name="new_password"
        type="password"
        autoComplete="new-password"
        required
        minLength={PASSWORD_MIN}
        maxLength={PASSWORD_MAX}
        hint={`At least ${PASSWORD_MIN} characters. You'll stay signed in here; other devices are signed out.`}
        error={f.fields.new_password}
      />
      <Field label="Confirm new password" name="confirm_password" type="password" autoComplete="new-password" required error={f.fields.confirm_password} />
      <button type="submit" disabled={f.busy}>
        {f.busy ? "Changing…" : "Change password"}
      </button>
    </form>
  );
}

function DeleteAccount() {
  const { deleteAccount } = useAuth();
  const navigate = useNavigate();
  const f = useFormState();
  const [confirming, setConfirming] = useState(false);
  const start = useRef<HTMLButtonElement>(null);
  // Opening focuses the password field (autoFocus); cancelling comes back here.
  useFocusOnChange(confirming, () => (confirming ? null : start.current));
  const [count, setCount] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listings
      .mine(controller.signal)
      .then(({ items }) => setCount(items.length))
      .catch(() => {});
    return () => controller.abort();
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = String(new FormData(event.currentTarget).get("password"));
    f.setError(null);
    if (!password) {
      f.setFields({ password: "Enter your password to confirm." });
      return;
    }
    f.setFields({});
    f.setBusy(true);
    try {
      await deleteAccount(password, () =>
        navigate("/", { replace: true, state: { notice: "Your account and everything in it has been deleted." } }),
      );
    } catch (err) {
      f.setBusy(false);
      if (err instanceof ApiError && err.status === 403) f.setFields({ password: err.message });
      else f.setError(formError(err));
    }
  }

  // "your account", "your account, your listing and its photos", "..., your 3 listings and their photos"
  const listed =
    count === null
      ? "your listings and their photos"
      : count === 1
        ? "your listing and its photos"
        : `your ${count} listings and their photos`;
  const what = count === 0 ? "your account" : `your account, ${listed}`;

  return (
    <section className="danger-zone" aria-labelledby="delete-title">
      <h2 id="delete-title">Delete account</h2>
      <p>
        This permanently deletes {what}. It can't be undone.
      </p>
      {!confirming ? (
        <button ref={start} type="button" className="danger" onClick={() => setConfirming(true)}>
          Delete my account…
        </button>
      ) : (
        <form ref={f.form} onSubmit={onSubmit} noValidate aria-label="Confirm account deletion">
          <FormMessages error={f.error} done={null} />
          <Field
            label="Your password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            autoFocus
            error={f.fields.password}
          />
          <p className="actions">
            <button type="submit" className="danger" disabled={f.busy}>
              {f.busy ? "Deleting…" : "Delete account permanently"}
            </button>
            <button type="button" className="secondary" disabled={f.busy} onClick={() => setConfirming(false)}>
              Cancel
            </button>
          </p>
        </form>
      )}
    </section>
  );
}
