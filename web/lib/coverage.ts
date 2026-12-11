/** Where Runns delivers, from the `coverage.cities` setting (Phase 4B, Part A). */
export type City = { slug: string; name: string; state: string; status: "live" | "soon" };

function names(list: City[]): string {
  const n = list.map((c) => c.name);
  return n.length <= 1 ? (n[0] ?? "") : `${n.slice(0, -1).join(", ")} and ${n.at(-1)}`;
}

export const liveCities = (cities: City[]) => cities.filter((c) => c.status === "live");
export const soonCities = (cities: City[]) => cities.filter((c) => c.status === "soon");

/** The hero kicker: where Runns is now, and where it's coming. */
export function coverageKicker(cities: City[]): string {
  const live = names(liveCities(cities));
  const soon = names(soonCities(cities));
  if (live && soon) return `Now in ${live} · soon in ${soon}`;
  if (live) return `Now in ${live}`;
  if (soon) return `Coming soon to ${soon}`;
  return "Market shopping across Nigeria";
}

/** The FAQ answer to "Which areas do you cover?". */
export function coverageAnswer(cities: City[]): string {
  const live = names(liveCities(cities));
  const soon = names(soonCities(cities));
  const now = live ? `${live} for now.` : "We're opening city by city.";
  const next = soon ? ` Coming soon: ${soon}.` : "";
  return `${now}${next} Drop your pin in the app and we confirm straight away.`;
}
