/**
 * The Add / Edit place form's state (spec phase-3 B2, B3). Pure, so it's tested without a
 * browser. The API checks the same rules again; these give instant feedback.
 *
 * - Areas and landmarks are one pin: a new point replaces it.
 * - A road is 2 to `maxPoints` points in the order entered: tap the map, or "Add point here"
 *   from the phone's GPS, which is refused when less accurate than `maxAccuracyM`.
 * - Undo removes the last point.
 */

export type PlaceKind = "road" | "area" | "landmark";
export type EditorPoint = { lat: number; lng: number; accuracy_m?: number };

export type EditorState = {
  name: string;
  kind: PlaceKind;
  points: EditorPoint[];
  error: string | null;
};

export type EditorLimits = { maxPoints: number; maxAccuracyM: number };

export const DEFAULT_LIMITS: EditorLimits = { maxPoints: 50, maxAccuracyM: 30 };

export type EditorAction =
  | { type: "name"; name: string }
  | { type: "kind"; kind: PlaceKind }
  | { type: "add"; point: EditorPoint }
  | { type: "move"; index: number; point: EditorPoint }
  | { type: "undo" }
  | { type: "reset"; state?: Partial<EditorState> };

export function initialEditor(state: Partial<EditorState> = {}): EditorState {
  return { name: "", kind: "road", points: [], error: null, ...state };
}

export function editorReducer(limits: EditorLimits = DEFAULT_LIMITS) {
  return (state: EditorState, action: EditorAction): EditorState => {
    switch (action.type) {
      case "name":
        return { ...state, name: action.name, error: null };
      case "kind": {
        if (action.kind === state.kind) return state;
        // A road's line doesn't make a pin (or the other way round): enter the shape again.
        const keep = action.kind !== "road" && state.kind !== "road";
        return { ...state, kind: action.kind, points: keep ? state.points : [], error: null };
      }
      case "add": {
        const { point } = action;
        if (point.accuracy_m !== undefined && point.accuracy_m > limits.maxAccuracyM) {
          return { ...state, error: `GPS is only accurate to ±${Math.round(point.accuracy_m)} m. Wait a moment, or tap the map.` };
        }
        if (state.kind !== "road") return { ...state, points: [point], error: null };
        if (state.points.length >= limits.maxPoints) {
          return { ...state, error: `A road can have up to ${limits.maxPoints} points.` };
        }
        return { ...state, points: [...state.points, point], error: null };
      }
      case "move": {
        if (action.index < 0 || action.index >= state.points.length) return state;
        const points = state.points.slice();
        points[action.index] = { lat: action.point.lat, lng: action.point.lng };
        return { ...state, points, error: null };
      }
      case "undo":
        return { ...state, points: state.points.slice(0, -1), error: null };
      case "reset":
        return initialEditor(action.state);
    }
  };
}

/** The shape is ready to save: a name, and one pin or a road of 2+ points. */
export function canSave(state: EditorState): boolean {
  if (state.name.trim().length < 2) return false;
  return state.kind === "road" ? state.points.length >= 2 : state.points.length === 1;
}

const EARTH_M = 6_371_000;

function metres(a: EditorPoint, b: EditorPoint): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * EARTH_M * Math.asin(Math.sqrt(h));
}

/** A road's length, for "4 points · 0.9 km of road". */
export function lineLengthM(points: EditorPoint[]): number {
  let total = 0;
  for (let i = 1; i < points.length; i += 1) total += metres(points[i - 1], points[i]);
  return total;
}

export function formatLength(m: number): string {
  return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`;
}

/** GeoJSON coordinates ([lng, lat]) to editor points. */
export function pointsFromGeometry(geometry: { type?: string; coordinates?: unknown }): EditorPoint[] {
  const coords = geometry.coordinates;
  if (geometry.type === "Point" && Array.isArray(coords)) return [{ lng: Number(coords[0]), lat: Number(coords[1]) }];
  if (geometry.type === "LineString" && Array.isArray(coords)) {
    return coords.map((c) => ({ lng: Number((c as number[])[0]), lat: Number((c as number[])[1]) }));
  }
  return [];
}
