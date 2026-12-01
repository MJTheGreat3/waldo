import { useEffect, useRef, useState, type FormEvent } from "react";

import { useFocusFirstError, useFocusOnChange, usePageTitle } from "../a11y";
import { admin, ApiError, type AdminUser, type AppSetting } from "../api";
import { fieldErrors, formError } from "../auth/errors";
import Field from "../components/Field";

const fmt = (s: AppSetting, n: number) => (s.kind === "int" ? String(n) : String(Number(n.toFixed(3))));

/** FR-026: the match thresholds and upload limits. Changes apply from the next match job or upload. */
function SettingsForm() {
  const [items, setItems] = useState<AppSetting[] | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState<string | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const savedRef = useRef<HTMLParagraphElement>(null);
  useFocusFirstError(form, fields);
  useFocusOnChange(saved, () => savedRef.current);

  function show(next: AppSetting[]) {
    setItems(next);
    setDraft(Object.fromEntries(next.map((s) => [s.key, fmt(s, s.value)])));
  }

  useEffect(() => {
    const controller = new AbortController();
    admin
      .settings(controller.signal)
      .then(({ items }) => show(items))
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true);
      });
    return () => controller.abort();
  }, []);

  if (loadFailed) {
    return (
      <p role="alert" className="alert">
        Could not load the settings. Check your connection and try again.
      </p>
    );
  }
  if (!items) return <p role="status">Loading…</p>;

  const changes = Object.fromEntries(
    items.filter((s) => draft[s.key] !== fmt(s, s.value)).map((s) => [s.key, Number(draft[s.key])]),
  );
  const dirty = Object.keys(changes).length > 0;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setFields({});
    try {
      show((await admin.saveSettings(changes)).items);
      setSaved(`Saved ${Object.keys(changes).length} change${Object.keys(changes).length === 1 ? "" : "s"}. They apply from the next match job or upload.`);
    } catch (err) {
      setFields(fieldErrors(err));
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form ref={form} onSubmit={submit} noValidate aria-labelledby="settings-title">
      <h2 id="settings-title">Settings</h2>
      {saved && (
        <p ref={savedRef} role="status" className="notice">
          {saved}
        </p>
      )}
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <div className="field-row">
        {items.map((s) => (
          <Field
            key={s.key}
            label={s.label}
            hint={`${s.help} Default ${fmt(s, s.default)}${s.changed ? " (changed)" : ""}.`}
            error={fields[s.key]}
            type="number"
            inputMode={s.kind === "int" ? "numeric" : "decimal"}
            min={s.minimum}
            max={s.maximum}
            step={s.kind === "int" ? 1 : 0.01}
            value={draft[s.key] ?? ""}
            onChange={(e) => {
              setSaved(null);
              setDraft({ ...draft, [s.key]: e.target.value });
            }}
          />
        ))}
      </div>
      <button type="submit" disabled={busy || !dirty}>
        Save changes
      </button>
    </form>
  );
}

/** Making moderators. Admins themselves are made in the database (runbook). */
function Roles() {
  const [email, setEmail] = useState("");
  const [found, setFound] = useState<AdminUser | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const messageRef = useRef<HTMLParagraphElement>(null);
  useFocusOnChange(found?.id, () => resultRef.current?.querySelector("h3"));
  useFocusOnChange(message, () => messageRef.current);

  async function find(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    setFound(null);
    try {
      setFound(await admin.findUser(email.trim()));
    } catch (err) {
      setError(err instanceof ApiError && err.status === 404 ? "No account with that email." : formError(err));
    } finally {
      setBusy(false);
    }
  }

  async function change(role: "user" | "moderator") {
    if (!found) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await admin.setRole(found.id, role);
      setFound(updated);
      setMessage(
        role === "moderator"
          ? `${updated.display_name} is a moderator now.`
          : `${updated.display_name} is no longer a moderator.`,
      );
    } catch (err) {
      setError(formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="roles-title" className="admin-roles">
      <h2 id="roles-title">Moderators</h2>
      <form className="search-row" onSubmit={find} noValidate>
        <Field
          label="Find an account by email"
          type="email"
          autoComplete="off"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <button type="submit" disabled={busy || !email.trim()}>
          Find
        </button>
      </form>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {message && (
        <p ref={messageRef} role="status" className="notice">
          {message}
        </p>
      )}
      {found && (
        <div ref={resultRef} className="admin-user">
          <h3>{found.display_name}</h3>
          <p className="hint">
            {found.email} · {found.role}
            {found.status === "suspended" ? " · suspended" : ""}
          </p>
          {found.role === "admin" ? (
            <p className="hint">Admins' roles are changed in the database.</p>
          ) : found.role === "moderator" ? (
            <button type="button" className="secondary" disabled={busy} onClick={() => change("user")}>
              Remove moderator role
            </button>
          ) : (
            <button type="button" disabled={busy} onClick={() => change("moderator")}>
              Make moderator
            </button>
          )}
        </div>
      )}
    </section>
  );
}

export default function Admin() {
  usePageTitle("Admin");
  return (
    <section className="card wide admin">
      <h1>Admin</h1>
      <p className="hint">Every change here is recorded in the audit trail.</p>
      <SettingsForm />
      <Roles />
    </section>
  );
}
