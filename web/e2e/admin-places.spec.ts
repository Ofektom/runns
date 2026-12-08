import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

import { mockCustomerApi } from "./customer-mock";
import { API, mockAuthApi } from "./mock-api";

// Admin Places (Phase 3 Part B): an admin adds a road; a customer then finds it.

type Place = {
  id: string;
  name: string;
  kind: string;
  source: string;
  hidden: boolean;
  hidden_reason: string | null;
  admin_locked: boolean;
  lat: number;
  lng: number;
  geometry: { type: string; coordinates: unknown };
  updated_at: string;
  updated_by: string | null;
};

const json = (route: Route, status: number, body: unknown) =>
  route.fulfill({ status, contentType: status >= 400 ? "application/problem+json" : "application/json", body: JSON.stringify(body) });

const OSM: Place = {
  id: "p-oron",
  name: "Oron Road",
  kind: "road",
  source: "osm",
  hidden: false,
  hidden_reason: null,
  admin_locked: false,
  lat: 5.0201,
  lng: 7.9302,
  geometry: { type: "LineString", coordinates: [[7.93, 5.02], [7.94, 5.021]] },
  updated_at: "2026-12-04T09:00:00Z",
  updated_by: "import",
};

async function mockPlacesApi(page: Page) {
  const places: Place[] = [{ ...OSM }];
  const posted: Array<Record<string, unknown>> = [];
  const counts = () => ({
    all: places.filter((p) => !p.hidden).length,
    road: places.filter((p) => !p.hidden && p.kind === "road").length,
    area: places.filter((p) => !p.hidden && p.kind === "area").length,
    landmark: places.filter((p) => !p.hidden && p.kind === "landmark").length,
    admin: places.filter((p) => p.source === "admin").length,
    hidden: places.filter((p) => p.hidden).length,
  });
  await page.route(`${API}/v1/admin/places**`, async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "GET") {
      const show = new URL(req.url()).searchParams.get("show") ?? "all";
      const items = places.filter((p) => (show === "hidden" ? p.hidden : show === "admin" ? p.source === "admin" : !p.hidden && (show === "all" || p.kind === show)));
      return json(route, 200, { items, counts: counts() });
    }
    const body = (req.postDataJSON() ?? {}) as Record<string, unknown>;
    if (path.endsWith("/check-duplicate")) {
      const near = String(body.name).toLowerCase().startsWith("oron");
      return json(route, 200, near ? [{ id: OSM.id, name: OSM.name, kind: "road", source: "osm", hidden: false, distance_m: 120 }] : []);
    }
    if (path.endsWith("/hide") || path.endsWith("/unhide")) {
      const p = places.find((x) => path.includes(x.id))!;
      p.hidden = path.endsWith("/hide");
      return json(route, 200, p);
    }
    posted.push(body);
    const points = body.points as Array<{ lat: number; lng: number }>;
    const place: Place = {
      id: `p-${places.length}`,
      name: String(body.name),
      kind: String(body.kind),
      source: "admin",
      hidden: false,
      hidden_reason: null,
      admin_locked: true,
      lat: points[Math.floor(points.length / 2)].lat,
      lng: points[Math.floor(points.length / 2)].lng,
      geometry: { type: points.length > 1 ? "LineString" : "Point", coordinates: points.map((p) => [p.lng, p.lat]) },
      updated_at: new Date().toISOString(),
      updated_by: "admin",
    };
    places.unshift(place);
    return json(route, 201, place);
  });
  return { places, posted };
}

test.beforeEach(async ({ page }) => {
  // No public tiles in tests: the map is unavailable and points are typed instead.
  await page.route("https://tiles.openfreemap.org/**", (route) => route.abort());
});

test("an ops admin adds Akpabio Street, and a customer finds it from the location screen", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "ops" });
  const api = await mockPlacesApi(page);
  await page.goto("/admin/places");
  await expect(page.getByRole("heading", { name: "Places" })).toBeVisible();
  await expect(page.getByText("Public places only", { exact: false }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: /Oron Road/ })).toBeVisible();

  await page.getByRole("button", { name: "+ Add a place" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("Akpabio Street");
  await expect(page.getByRole("radio", { name: "Road" })).toBeChecked();
  for (const [lat, lng] of [["5.03", "7.92"], ["5.03", "7.925"], ["5.03", "7.93"]]) {
    await page.getByRole("textbox", { name: "Latitude" }).fill(lat);
    await page.getByRole("textbox", { name: "Longitude" }).fill(lng);
    await page.getByRole("button", { name: "Add point", exact: true }).click();
  }
  await expect(page.getByText(/3 points · 1\.1 km of road/)).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByText(/2 points · 554 m of road/)).toBeVisible();
  await page.getByRole("textbox", { name: "Latitude" }).fill("5.03");
  await page.getByRole("textbox", { name: "Longitude" }).fill("7.93");
  await page.getByRole("button", { name: "Add point", exact: true }).click();
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations.filter((v) => v.impact === "serious" || v.impact === "critical").map((v) => v.id)).toEqual([]);
  await page.getByRole("button", { name: "Save road" }).click();
  await expect(page.getByRole("cell", { name: /Akpabio Street/ })).toBeVisible();
  expect(api.posted[0]).toMatchObject({ name: "Akpabio Street", kind: "road", confirm_duplicate: false });
  expect((api.posted[0].points as unknown[]).length).toBe(3);

  // The customer's location search now finds it.
  const added = api.places.find((p) => p.name === "Akpabio Street")!;
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await mockCustomerApi(page, { places: [{ name: added.name, kind: added.kind, lat: added.lat, lng: added.lng }] });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation({ latitude: 5.0377, longitude: 7.9128 });
  await page.goto("/order");
  await page.getByLabel("Type your list").fill("garri 2 paint\nugwu 1000\ntomatoes 2000");
  await page.getByRole("button", { name: "Read my list" }).click();
  await page.getByRole("button", { name: "Set delivery location" }).click();
  await page.getByRole("combobox", { name: "Search street or area" }).fill("akpabio");
  await expect(page.getByRole("option", { name: /Akpabio Street/ })).toBeVisible();
});

test("a similar place nearby is flagged before saving", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "owner" });
  await mockPlacesApi(page);
  await page.goto("/admin/places");
  await page.getByRole("button", { name: "+ Add a place" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("Oron Rd");
  await page.getByRole("textbox", { name: "Latitude" }).fill("5.0202");
  await page.getByRole("textbox", { name: "Longitude" }).fill("7.9301");
  await page.getByRole("button", { name: "Add point", exact: true }).click();
  await expect(page.getByText("A similar place is 120 m away")).toBeVisible();
  await expect(page.getByRole("button", { name: "Hide it, save mine" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Different place, save anyway" })).toBeVisible();
});

test("a view-only admin sees places but no buttons to change them", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "finance" });
  await mockPlacesApi(page);
  await page.goto("/admin/places");
  await expect(page.getByRole("cell", { name: /Oron Road/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "+ Add a place" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Hide" })).toHaveCount(0);
});

test("support doesn't see Finance in the admin menu", async ({ page }) => {
  await mockAuthApi(page, { signedIn: true, role: "support" });
  await page.route(`${API}/v1/admin/**`, (route) =>
    route.request().url().includes("/auth/") ? route.fallback() : json(route, 200, []),
  );
  await page.goto("/admin");
  await expect(page.getByRole("link", { name: "Places" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Finance" })).toHaveCount(0);
});
