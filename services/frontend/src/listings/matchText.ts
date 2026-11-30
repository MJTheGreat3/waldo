import type { Band, Kind, Signals, Verdict } from "../api";

/** Bands as likelihoods, never certainties (AC-06). */
export const BAND_LABELS: Record<Band, string> = {
  high: "Strong match",
  medium: "Possible match",
  low: "Weak match",
};

/** The signals that point to a match, in plain words, strongest first. */
export function reasons(signals: Signals): string[] {
  const out: string[] = [];
  if (signals.visual >= 0.85) out.push("The photos look very alike");
  else if (signals.visual >= 0.6) out.push("The photos look alike");
  else out.push("The photos look a little alike");
  if (signals.category >= 1) out.push("Same category");
  if (signals.area >= 1) out.push("Same place");
  else if (signals.area > 0) out.push("A similar place");
  if (signals.time >= 0.99) out.push("Around the same time");
  else if (signals.time >= 0.5) out.push("A few weeks apart");
  return out;
}

/** The feedback question, from the side of whoever is asking. */
export function question(myKind: Kind): string {
  return myKind === "lost" ? "Is this your item?" : "Is this the item you found?";
}

export const VERDICT_BUTTONS: { verdict: Verdict; label: string }[] = [
  { verdict: "confirmed", label: "Yes, this is it" },
  { verdict: "helpful", label: "Could be" },
  { verdict: "not_helpful", label: "No" },
];

export const VERDICT_SAVED: Record<Verdict, string> = {
  confirmed: "Saved: you said this is it.",
  helpful: "Saved: you said it could be.",
  not_helpful: "Saved: you said this is not it.",
};
