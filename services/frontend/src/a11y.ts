import { useEffect, useRef, type RefObject } from "react";
import { useLocation } from "react-router";

/** Sets the tab title, e.g. "My listings · Waldo", or just "Waldo". */
export function usePageTitle(title?: string) {
  useEffect(() => {
    document.title = title ? `${title} · Waldo` : "Waldo";
  }, [title]);
}

/**
 * Focuses `target` (see focusStatic) whenever `value` changes, but not on the first render.
 * Comparing with the last value, not counting renders, keeps StrictMode's
 * second mount from stealing focus.
 */
export function useFocusOnChange<T>(value: T, target: () => HTMLElement | null | undefined) {
  const last = useRef(value);
  useEffect(() => {
    if (Object.is(last.current, value)) return;
    last.current = value;
    focusStatic(target());
  }, [value]);
}

/** After a submit that marked fields invalid, puts focus on the first of them. */
export function useFocusFirstError(form: RefObject<HTMLFormElement | null>, fields: Record<string, string>) {
  useEffect(() => {
    if (Object.keys(fields).length) form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [form, fields]);
}

/** Focuses a heading (or anything) that isn't focusable by itself, without adding it to the tab order. */
export function focusStatic(el: HTMLElement | null | undefined) {
  if (!el) return;
  // Links, buttons and fields are focusable already (tabIndex 0); a heading needs tabindex="-1".
  if (el.tabIndex < 0 && !el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
  el.focus();
}

/**
 * On a new page, puts focus on its heading so screen readers announce it and
 * the next Tab starts from the content, not from the link that was clicked.
 * A notice the page opens with (data-page-focus, e.g. "Saved as a draft.")
 * comes first so it is heard. A page still loading gets focus on main, then
 * on its heading when that appears, unless the user has moved on by then.
 */
export function useFocusPageOnNavigate(main: RefObject<HTMLElement | null>) {
  const { pathname } = useLocation();
  const last = useRef(pathname);
  useEffect(() => {
    const root = main.current;
    if (last.current === pathname || !root) return;
    last.current = pathname;
    const find = () => root.querySelector<HTMLElement>("[data-page-focus], h1");
    const found = find();
    if (found) return focusStatic(found);
    focusStatic(root);
    const observer = new MutationObserver(() => {
      const heading = find();
      if (!heading) return;
      observer.disconnect();
      if (document.activeElement === root) focusStatic(heading);
    });
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [main, pathname]);
}
