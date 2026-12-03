/**
 * Short vibrations on key taps where the phone supports them (Android Chrome; iOS ignores
 * navigator.vibrate). Off when the customer prefers reduced motion. Never throws.
 */
function allowed(): boolean {
  try {
    return (
      typeof navigator !== "undefined" &&
      typeof navigator.vibrate === "function" &&
      !window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  } catch {
    return false;
  }
}

function buzz(pattern: number | number[]): void {
  if (!allowed()) return;
  try {
    navigator.vibrate(pattern);
  } catch {
    // some browsers throw outside a user gesture
  }
}

export const haptics = {
  tap: () => buzz(10),
  success: () => buzz([10, 40, 10]),
  warn: () => buzz(30),
};
