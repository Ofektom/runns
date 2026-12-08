"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useReducer, useState } from "react";

import { PlacesMap } from "@/components/admin/places-map";
import { Button } from "@/components/ui/button";
import { canEditPlaces } from "@/lib/admin/roles";
import {
  canSave,
  DEFAULT_LIMITS,
  editorReducer,
  formatLength,
  initialEditor,
  lineLengthM,
  pointsFromGeometry,
  type EditorAction,
  type EditorPoint,
  type EditorState,
  type PlaceKind,
} from "@/lib/admin/place-editor";
import { api, problemMessage } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";
import { useAuth } from "@/lib/auth/auth-context";
import { cn } from "@/lib/utils";

type Place = components["schemas"]["AdminPlaceOut"];
type Duplicate = components["schemas"]["DuplicateOut"];
type Show = "all" | "road" | "area" | "landmark" | "admin" | "hidden";

const FILTERS: { key: Show; label: string }[] = [
  { key: "all", label: "All" },
  { key: "road", label: "Roads" },
  { key: "area", label: "Areas" },
  { key: "landmark", label: "Landmarks" },
  { key: "admin", label: "Added by admins" },
  { key: "hidden", label: "Hidden" },
];
const KINDS: { key: PlaceKind; label: string }[] = [
  { key: "road", label: "Road" },
  { key: "area", label: "Area" },
  { key: "landmark", label: "Landmark" },
];
const KIND_STYLE: Record<string, string> = { road: "bg-[#e6edf7] text-[#30507a]", area: "bg-ground text-ink", landmark: "bg-warning-bg text-warning" };
const NO_POINTS: EditorPoint[] = [];
export const PUBLIC_ONLY = "Public places only: streets, estates, churches, schools, junctions. Never a customer's home or anything taken from an order.";

class ProblemFailure extends Error {
  constructor(
    message: string,
    public status: number,
    public body: Record<string, unknown>,
  ) {
    super(message);
  }
}

async function data<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data: d, error, response } = await call;
  if (error !== undefined || d === undefined) throw new ProblemFailure(problemMessage(error), response.status, (error ?? {}) as Record<string, unknown>);
  return d;
}

const when = (iso: string) => new Date(iso).toLocaleDateString("en-NG", { timeZone: "Africa/Lagos", day: "numeric", month: "short" });

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

function useGps(active: boolean): { point: EditorPoint | null; error: string | null } {
  const [point, setPoint] = useState<EditorPoint | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!active || typeof navigator === "undefined" || !navigator.geolocation) return;
    const id = navigator.geolocation.watchPosition(
      (p) => {
        setError(null);
        setPoint({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: p.coords.accuracy });
      },
      () => setError("Location is off. Tap the map instead."),
      { enableHighAccuracy: true, maximumAge: 5_000, timeout: 20_000 },
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [active]);
  return { point, error };
}

function Editor({
  place,
  state,
  dispatch,
  mapFailed,
  onClose,
  onSaved,
  onOpen,
  center,
}: {
  place: Place | null;
  state: EditorState;
  dispatch: (action: EditorAction) => void;
  mapFailed: boolean;
  onClose: () => void;
  onSaved: (p: Place) => void;
  onOpen: (id: string) => void;
  center: (p: { lat: number; lng: number }) => void;
}) {
  const gps = useGps(true);
  const [typed, setTyped] = useState({ lat: "", lng: "" });
  // Matches from a refused save, kept only while the name and shape are unchanged.
  const [refused, setRefused] = useState<{ key: string; matches: Duplicate[] } | null>(null);
  const client = useQueryClient();

  // The live duplicate warning while the form is open (B5), asked half a second after typing stops.
  const name = state.name.trim();
  const ready = name.length >= 2 && state.points.length > 0;
  const current = JSON.stringify({ name, points: state.points });
  const check = useDebounced(current, 500);
  const live = useQuery({
    queryKey: ["admin", "place-duplicates", check, place?.id],
    queryFn: () => {
      const body = JSON.parse(check) as { name: string; points: EditorPoint[] };
      return data(api.POST("/v1/admin/places/check-duplicate", { body: { ...body, exclude_id: place?.id ?? null } }));
    },
    enabled: ready,
  });
  const dupes = !ready ? [] : refused?.key === current ? refused.matches : (live.data ?? []);

  const save = useMutation({
    mutationFn: (opts: { confirm_duplicate?: boolean; hide_place_id?: string }) => {
      const points = state.points.map((p) => ({ lat: p.lat, lng: p.lng, accuracy_m: p.accuracy_m ?? null }));
      if (place) {
        return data(api.PATCH("/v1/admin/places/{place_id}", { params: { path: { place_id: place.id } }, body: { name, kind: state.kind, points } }));
      }
      return data(api.POST("/v1/admin/places", { body: { name, kind: state.kind, points, confirm_duplicate: Boolean(opts.confirm_duplicate), hide_place_id: opts.hide_place_id ?? null } }));
    },
    onSuccess: (p) => {
      void client.invalidateQueries({ queryKey: ["admin", "places"] });
      onSaved(p);
    },
    onError: (e) => {
      if (e instanceof ProblemFailure && e.body.code === "possible_duplicate") setRefused({ key: current, matches: (e.body.matches as Duplicate[]) ?? [] });
    },
  });
  const dupe = dupes[0];
  const isDupeError = save.error instanceof ProblemFailure && save.error.body.code === "possible_duplicate";
  const length = lineLengthM(state.points);
  const add = useCallback((p: EditorPoint) => dispatch({ type: "add", point: p }), [dispatch]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-ink">{place ? "Edit place" : "Add a place"}</h2>
        <button type="button" aria-label="Close" onClick={onClose} className="rounded-full p-1 text-muted hover:bg-ground">
          <X aria-hidden="true" className="size-5" />
        </button>
      </div>
      <label className="text-sm font-semibold text-ink">
        Name
        <input
          value={state.name}
          onChange={(e) => dispatch({ type: "name", name: e.target.value })}
          maxLength={160}
          className="mt-1 h-12 w-full rounded-xl border border-line-strong px-3 font-normal"
        />
      </label>
      <div>
        <p className="mb-1 text-sm font-semibold text-ink">Kind</p>
        <div role="radiogroup" aria-label="Kind" className="inline-flex rounded-full bg-ground p-1">
          {KINDS.map((k) => (
            <button
              key={k.key}
              type="button"
              role="radio"
              aria-checked={state.kind === k.key}
              onClick={() => dispatch({ type: "kind", kind: k.key })}
              className="rounded-full px-4 py-2 text-sm text-ink aria-checked:bg-primary aria-checked:text-white"
            >
              {k.label}
            </button>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-3 rounded-xl bg-ground p-3 text-sm">
        <span>
          <strong className="block text-ink">
            {state.kind === "road"
              ? `${state.points.length} ${state.points.length === 1 ? "point" : "points"} · ${formatLength(length)} of road`
              : state.points.length
                ? "Pin placed"
                : "No pin yet"}
          </strong>
          <span className="text-muted">
            {state.kind === "road" ? `Add a point at each bend or junction. Up to ${DEFAULT_LIMITS.maxPoints}.` : "Tap the map where it is."}
          </span>
        </span>
        <Button type="button" variant="outline" size="sm" onClick={() => dispatch({ type: "undo" })} disabled={!state.points.length}>
          Undo
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={() => gps.point && add(gps.point)}
          disabled={!gps.point}
          className="flex min-h-14 flex-col items-center justify-center rounded-xl bg-[#dcf8c6] px-2 text-sm font-semibold text-primary-dark disabled:opacity-50"
        >
          Add point here
          <span className="text-xs font-normal">{gps.point ? `GPS · ±${Math.round(gps.point.accuracy_m ?? 0)} m` : (gps.error ?? "Finding GPS…")}</span>
        </button>
        <span className="flex min-h-14 flex-col items-center justify-center rounded-xl border border-line-strong px-2 text-center text-sm font-semibold text-ink">
          Tap the map
          <span className="text-xs font-normal text-muted">to add a point</span>
        </span>
      </div>
      {mapFailed ? (
        <form
          className="flex items-end gap-2 text-xs text-muted"
          onSubmit={(e) => {
            e.preventDefault();
            add({ lat: Number(typed.lat), lng: Number(typed.lng) });
            setTyped({ lat: "", lng: "" });
          }}
        >
          <label className="flex-1">
            Latitude
            <input aria-label="Latitude" value={typed.lat} onChange={(e) => setTyped({ ...typed, lat: e.target.value })} className="mt-1 h-9 w-full rounded-md border border-line px-2 text-sm text-ink" />
          </label>
          <label className="flex-1">
            Longitude
            <input aria-label="Longitude" value={typed.lng} onChange={(e) => setTyped({ ...typed, lng: e.target.value })} className="mt-1 h-9 w-full rounded-md border border-line px-2 text-sm text-ink" />
          </label>
          <Button type="submit" size="sm" variant="outline" disabled={!Number(typed.lat) || !Number(typed.lng)}>
            Add point
          </Button>
        </form>
      ) : null}
      {state.error ? (
        <p role="alert" className="text-sm text-critical">
          {state.error}
        </p>
      ) : null}
      {dupe && !place ? (
        <div role="alert" className="flex flex-col gap-2 rounded-xl border border-[#f0c98a] bg-warning-bg p-3 text-sm text-ink">
          <strong>A similar place is {dupe.distance_m} m away</strong>
          <span>
            &ldquo;{dupe.name}&rdquo; · {dupe.kind} · {dupe.source === "osm" ? "OpenStreetMap" : "Admin"}
            {dupe.hidden ? " · hidden" : ""}. Is it the same {dupe.kind === "road" ? "street" : "place"}?
          </span>
          <div className="flex flex-wrap gap-2">
            <Button type="button" size="sm" variant="outline" onClick={() => onOpen(dupe.id)}>
              Open it
            </Button>
            <Button type="button" size="sm" variant="outline" onClick={() => save.mutate({ hide_place_id: dupe.id })} disabled={!canSave(state) || dupe.hidden}>
              Hide it, save mine
            </Button>
          </div>
          <button type="button" className="text-left font-semibold text-warning underline" onClick={() => save.mutate({ confirm_duplicate: true })} disabled={!canSave(state)}>
            Different place, save anyway
          </button>
        </div>
      ) : null}
      {save.error && !isDupeError ? (
        <p role="alert" className="text-sm text-critical">
          {save.error.message}
        </p>
      ) : null}
      <p className="text-xs text-muted">{PUBLIC_ONLY}</p>
      <Button type="button" className="h-12" onClick={() => save.mutate({})} disabled={!canSave(state) || save.isPending || (Boolean(dupe) && !place)}>
        {state.kind === "road" ? "Save road" : "Save place"}
      </Button>
      {state.points[0] ? (
        <button type="button" className="text-xs text-muted underline" onClick={() => center(state.points[0])}>
          Show on the map
        </button>
      ) : null}
    </div>
  );
}

/** admin-places: the places that feed address search, the pin label and the street line. */
export function PlacesAdmin() {
  const client = useQueryClient();
  const canEdit = canEditPlaces(useAuth().admin?.role);
  const [show, setShow] = useState<Show>("all");
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<{ place: Place | null } | null>(null);
  const [mapFailed, setMapFailed] = useState(false);
  const [center, setCenter] = useState<{ lat: number; lng: number } | null>(null);
  const reduce = useMemo(() => editorReducer(DEFAULT_LIMITS), []);
  const [draft, dispatch] = useReducer(reduce, undefined, () => initialEditor());
  const startEditing = (place: Place | null) => {
    dispatch({
      type: "reset",
      state: place ? { name: place.name, kind: place.kind as PlaceKind, points: pointsFromGeometry(place.geometry) } : undefined,
    });
    setEditing({ place });
  };
  const places = useQuery({
    queryKey: ["admin", "places", show, q],
    queryFn: () => data(api.GET("/v1/admin/places", { params: { query: { show, q: q.trim() || null } } })),
    placeholderData: (prev) => prev,
  });
  const hide = useMutation({
    mutationFn: ({ id, hidden }: { id: string; hidden: boolean }) =>
      hidden
        ? data(api.POST("/v1/admin/places/{place_id}/hide", { params: { path: { place_id: id } }, body: { reason: null } }))
        : data(api.POST("/v1/admin/places/{place_id}/unhide", { params: { path: { place_id: id } } })),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["admin", "places"] }),
  });
  const onMapAdd = useCallback((p: EditorPoint) => dispatch({ type: "add", point: p }), []);
  const onMapMove = useCallback((index: number, p: EditorPoint) => dispatch({ type: "move", index, point: p }), []);
  const items = useMemo(() => places.data?.items ?? [], [places.data]);
  const counts = places.data?.counts;
  const open = (id: string) => {
    const p = items.find((x) => x.id === id);
    if (p) {
      setCenter({ lat: p.lat, lng: p.lng });
      if (p.source === "admin" && canEdit) startEditing(p);
    } else {
      setShow("all");
      setQ("");
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
        <div>
          <h1 className="text-[28px] font-semibold text-ink">Places</h1>
          <p className="max-w-xl text-sm text-muted">
            {counts ? `${counts.all - counts.admin} from OpenStreetMap · ${counts.admin} added by admins · ${counts.hidden} hidden. ` : ""}
            Used for address search, the name under the pin and &ldquo;Aniekan is on Aka Road&rdquo;.
          </p>
        </div>
        <div className="flex flex-col items-start gap-2 md:items-end">
          {canEdit ? (
            <Button
              type="button"
              className="rounded-full"
              onClick={() => startEditing(null)}
            >
              + Add a place
            </Button>
          ) : null}
          <p className="max-w-sm text-xs text-muted md:text-right">{PUBLIC_ONLY}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          aria-label="Search places"
          placeholder="Search places"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="h-11 w-full rounded-xl border border-line-strong bg-card px-3 md:w-72"
        />
        <div role="tablist" aria-label="Filter places" className="flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              role="tab"
              aria-selected={show === f.key}
              onClick={() => setShow(f.key)}
              className="rounded-full border border-line-strong bg-card px-3.5 py-2 text-sm text-ink aria-selected:border-ink aria-selected:bg-ink aria-selected:text-white"
            >
              {f.label} {counts ? counts[f.key] : ""}
            </button>
          ))}
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <div className="overflow-hidden rounded-2xl border border-line bg-card">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th className="px-4 py-3 font-normal">Name</th>
                <th className="font-normal">Kind</th>
                <th className="hidden font-normal sm:table-cell">Source</th>
                <th className="font-normal">Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((p) => (
                <tr key={p.id} className={cn("border-b border-line last:border-0", p.hidden && "text-muted")}>
                  <td className="px-4 py-3">
                    <button type="button" className="text-left font-semibold" onClick={() => setCenter({ lat: p.lat, lng: p.lng })}>
                      {p.name}
                    </button>
                    <span className="block text-xs text-muted">
                      {p.hidden ? `Hidden ${when(p.updated_at)}${p.hidden_reason ? ` · "${p.hidden_reason}"` : ""}` : `${p.source === "osm" ? "Import" : "Added"} ${when(p.updated_at)}`}
                    </span>
                  </td>
                  <td>
                    <span className={cn("rounded-md px-2 py-0.5 text-xs", KIND_STYLE[p.kind])}>{p.kind[0].toUpperCase() + p.kind.slice(1)}</span>
                  </td>
                  <td className="hidden sm:table-cell">{p.source === "osm" ? "OpenStreetMap" : <span className="rounded-md bg-tint px-2 py-0.5 text-xs text-primary-dark">Admin</span>}</td>
                  <td>
                    <span className={cn("inline-flex items-center gap-1.5", p.hidden ? "text-critical" : "text-primary")}>
                      <span aria-hidden="true" className={cn("size-2 rounded-full", p.hidden ? "bg-critical" : "bg-primary")} />
                      {p.hidden ? "Hidden" : "Active"}
                    </span>
                  </td>
                  <td className="pr-4 text-right">
                    {canEdit ? (
                      p.hidden ? (
                        <button type="button" className="font-semibold text-primary underline" onClick={() => hide.mutate({ id: p.id, hidden: false })}>
                          Unhide
                        </button>
                      ) : p.source === "admin" ? (
                        <button type="button" className="font-semibold text-primary underline" onClick={() => startEditing(p)}>
                          Edit
                        </button>
                      ) : (
                        <button type="button" className="font-semibold text-primary underline" onClick={() => hide.mutate({ id: p.id, hidden: true })}>
                          Hide
                        </button>
                      )
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {places.data && !items.length ? <p className="p-4 text-sm text-muted">No places match.</p> : null}
          <p className="border-t border-line p-4 text-xs text-muted">
            OpenStreetMap places can be hidden, not edited. Re-running the import never un-hides a place or overwrites an admin&apos;s change. Every change is in the audit log.
          </p>
          {places.error || hide.error ? (
            <p role="alert" className="p-4 text-sm text-critical">
              {(places.error ?? hide.error)?.message}
            </p>
          ) : null}
        </div>
        <div
          className={cn(
            "relative overflow-hidden rounded-2xl border border-line bg-[#e6efe9]",
            editing ? "fixed inset-0 z-40 rounded-none border-0 lg:relative lg:inset-auto lg:z-auto lg:min-h-[640px] lg:rounded-2xl lg:border" : "hidden min-h-[640px] lg:block",
          )}
        >
          <PlacesMap
            places={items}
            draft={editing ? draft.points : NO_POINTS}
            editing={Boolean(editing)}
            center={center}
            onAdd={onMapAdd}
            onMove={onMapMove}
            onUnavailable={() => setMapFailed(true)}
          />
          {editing ? (
            <>
              <div className="absolute top-3 left-3 z-10 flex items-center gap-2">
                <button type="button" aria-label="Back to the list" onClick={() => setEditing(null)} className="flex size-11 items-center justify-center rounded-full bg-card shadow lg:hidden">
                  <ChevronLeft aria-hidden="true" className="size-5" />
                </button>
                <span className="rounded-full bg-ink px-4 py-2 text-sm font-semibold text-white">Click along the road to add points</span>
              </div>
              <div className="absolute inset-x-0 bottom-0 z-10 max-h-[70dvh] overflow-y-auto rounded-t-[28px] bg-card p-4 shadow-[0_-8px_30px_rgba(23,32,27,0.15)] lg:inset-x-auto lg:top-4 lg:right-4 lg:bottom-auto lg:max-h-[calc(100%-2rem)] lg:w-[300px] lg:rounded-2xl">
                <Editor
                  key={editing.place?.id ?? "new"}
                  place={editing.place}
                  state={draft}
                  dispatch={dispatch}
                  mapFailed={mapFailed}
                  onClose={() => setEditing(null)}
                  onSaved={(p) => {
                    setEditing(null);
                    setCenter({ lat: p.lat, lng: p.lng });
                  }}
                  onOpen={open}
                  center={setCenter}
                />
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
