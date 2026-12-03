/**
 * Moving between app steps: the View Transitions API where the browser has it (Chrome 111+,
 * iOS 18+), a short fade otherwise, and an instant change under prefers-reduced-motion.
 */
type Router = { push: (href: string) => void; replace?: (href: string) => void; back?: () => void };

export type Direction = "forward" | "back";

export function prefersReducedMotion(): boolean {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

type ViewTransitionDocument = Document & { startViewTransition?: (update: () => void) => unknown };

/** How the change will be animated in this browser: "view-transition", "fade" or "none". */
export function transitionKind(doc: ViewTransitionDocument | undefined = globalThis.document): "view-transition" | "fade" | "none" {
  if (!doc || prefersReducedMotion()) return "none";
  return typeof doc.startViewTransition === "function" ? "view-transition" : "fade";
}

export function go(router: Router, href: string, direction: Direction = "forward", replace = false): void {
  const navigate = () => (replace && router.replace ? router.replace(href) : router.push(href));
  const doc = globalThis.document as ViewTransitionDocument | undefined;
  const kind = transitionKind(doc);
  if (kind === "none" || !doc) {
    navigate();
    return;
  }
  doc.documentElement.dataset.direction = direction;
  if (kind === "view-transition" && doc.startViewTransition) {
    doc.startViewTransition(navigate);
    return;
  }
  doc.documentElement.classList.add("app-fade");
  navigate();
  window.setTimeout(() => doc.documentElement.classList.remove("app-fade"), 160);
}
