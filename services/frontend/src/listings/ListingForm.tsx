import { useRef, useState, type FormEvent, type ReactNode } from "react";

import { useFocusFirstError } from "../a11y";
import type { Category, Kind, Listing, ListingInput } from "../api";
import { fieldErrors, formError } from "../auth/errors";
import Field, { SelectField, TextAreaField } from "../components/Field";
import { fromLocalInput, toLocalInput } from "./dates";
import { CATEGORIES, KIND_LABELS } from "./labels";

// Same limits as the api's schemas, checked here first for quicker feedback.
const TITLE = { min: 2, max: 100 };
const DESCRIPTION = { min: 10, max: 1000 };
const AREA = { min: 2, max: 100 };
const FUTURE_SLACK_MS = 10 * 60 * 1000;

const FIELDS = ["kind", "title", "description", "category", "area", "occurred_from", "occurred_to"] as const;

type Values = Omit<ListingInput, "occurred_from" | "occurred_to"> & { occurred_from: string; occurred_to: string };

function length(errors: Record<string, string>, field: string, value: string, { min, max }: { min: number; max: number }) {
  const n = value.trim().length;
  if (n < min) errors[field] = `Use at least ${min} characters.`;
  else if (n > max) errors[field] = `Use at most ${max} characters.`;
}

/** Client-side checks; returns the ISO dates alongside any errors. */
function validate(values: Values) {
  const errors: Record<string, string> = {};
  length(errors, "title", values.title, TITLE);
  length(errors, "description", values.description, DESCRIPTION);
  length(errors, "area", values.area, AREA);
  const from = fromLocalInput(values.occurred_from);
  const to = fromLocalInput(values.occurred_to);
  if (!from) errors.occurred_from = "Enter a date and time.";
  if (!to) errors.occurred_to = "Enter a date and time.";
  if (from && to) {
    if (from > to) errors.occurred_to = "This must be after the earliest time.";
    else if (Date.parse(to) > Date.now() + FUTURE_SLACK_MS) errors.occurred_to = "This can't be in the future.";
  }
  return { errors, from, to };
}

type Props = {
  /** The listing being edited, or null to create one. */
  listing: Listing | null;
  defaultKind?: Kind;
  submitLabel: string;
  busyLabel: string;
  /** Receives every field when creating, and only the changed ones when editing. */
  onSubmit: (values: Partial<ListingInput>) => Promise<void>;
  /** Extra controls shown above the submit button (the photo picker). */
  children?: ReactNode;
};

export default function ListingForm({ listing, defaultKind = "lost", submitLabel, busyLabel, onSubmit, children }: Props) {
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, fields);
  const [busy, setBusy] = useState(false);
  const now = toLocalInput(new Date());

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const values = Object.fromEntries(FIELDS.map((f) => [f, String(form.get(f) ?? "")])) as Values;
    if (listing) values.kind = listing.kind;

    const { errors, from, to } = validate(values);
    setFields(errors);
    if (Object.keys(errors).length || !from || !to) {
      setError("Please check the highlighted fields.");
      return;
    }

    const full: ListingInput = {
      kind: values.kind,
      title: values.title.trim(),
      description: values.description.trim(),
      category: values.category as Category,
      area: values.area.trim(),
      occurred_from: from,
      occurred_to: to,
    };
    let body: Partial<ListingInput> = full;
    if (listing) {
      // Send only what changed. Dates are compared at the minute the input
      // shows, so an untouched date keeps its stored seconds.
      body = {};
      for (const key of ["title", "description", "category", "area"] as const) {
        if (full[key] !== listing[key]) Object.assign(body, { [key]: full[key] });
      }
      for (const key of ["occurred_from", "occurred_to"] as const) {
        if (values[key] !== toLocalInput(new Date(listing[key]))) body[key] = full[key];
      }
    }

    setError(null);
    setBusy(true);
    try {
      await onSubmit(body);
    } catch (err) {
      const apiFields = fieldErrors(err);
      // Errors the api can't pin to one field (a bad date range) arrive as "body".
      const loose = Object.entries(apiFields)
        .filter(([key]) => !(FIELDS as readonly string[]).includes(key))
        .map(([, msg]) => msg);
      setFields(apiFields);
      setError(loose.length ? loose.join(" ") : formError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      <form ref={form} onSubmit={submit} noValidate>
        {listing ? (
          <p>
            <strong>{KIND_LABELS[listing.kind]} item.</strong> This can't be changed after the listing is created.
          </p>
        ) : (
          <fieldset className="field">
            <legend>Did you lose or find something?</legend>
            {(["lost", "found"] as const).map((kind) => (
              <label key={kind} className="choice">
                <input type="radio" name="kind" value={kind} defaultChecked={kind === defaultKind} />
                {kind === "lost" ? "I lost something" : "I found something"}
              </label>
            ))}
          </fieldset>
        )}
        <Field
          label="Title"
          name="title"
          required
          maxLength={TITLE.max}
          defaultValue={listing?.title}
          hint="For example: Black Lenovo laptop charger"
          error={fields.title}
        />
        <SelectField
          label="Category"
          name="category"
          options={CATEGORIES}
          defaultValue={listing?.category ?? "other"}
          error={fields.category}
        />
        <TextAreaField
          label="Description"
          name="description"
          required
          rows={5}
          maxLength={DESCRIPTION.max}
          defaultValue={listing?.description}
          hint="Colour, brand, marks, what was with it. Leave out anything only the owner should know, so it can be used to check a claim."
          error={fields.description}
        />
        <Field
          label="Where"
          name="area"
          required
          maxLength={AREA.max}
          defaultValue={listing?.area}
          hint="A building or area, such as Library 2nd floor. Not an exact address."
          error={fields.area}
        />
        <div className="field-row">
          <Field
            label="Earliest time"
            name="occurred_from"
            type="datetime-local"
            required
            max={now}
            defaultValue={listing ? toLocalInput(new Date(listing.occurred_from)) : undefined}
            error={fields.occurred_from}
          />
          <Field
            label="Latest time"
            name="occurred_to"
            type="datetime-local"
            required
            max={now}
            defaultValue={listing ? toLocalInput(new Date(listing.occurred_to)) : undefined}
            hint="Not sure exactly when? Give a range."
            error={fields.occurred_to}
          />
        </div>
        {children}
        <button type="submit" disabled={busy}>
          {busy ? busyLabel : submitLabel}
        </button>
      </form>
    </>
  );
}
