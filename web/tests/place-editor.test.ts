import { describe, expect, it } from "vitest";

import {
  canSave,
  editorReducer,
  formatLength,
  initialEditor,
  lineLengthM,
  pointsFromGeometry,
  type EditorState,
} from "@/lib/admin/place-editor";

const reduce = editorReducer({ maxPoints: 3, maxAccuracyM: 30 });
const run = (state: EditorState, ...actions: Parameters<typeof reduce>[1][]) => actions.reduce(reduce, state);

describe("place editor", () => {
  it("adds road points in order, undoes the last, and stops at the most points", () => {
    const s = run(
      initialEditor({ name: "Akpabio Street" }),
      { type: "add", point: { lat: 5.03, lng: 7.92 } },
      { type: "add", point: { lat: 5.03, lng: 7.925 } },
    );
    expect(s.points).toHaveLength(2);
    expect(canSave(s)).toBe(true);
    const undone = reduce(s, { type: "undo" });
    expect(undone.points).toEqual([{ lat: 5.03, lng: 7.92 }]);
    expect(canSave(undone)).toBe(false);
    const full = run(s, { type: "add", point: { lat: 5.03, lng: 7.93 } }, { type: "add", point: { lat: 5.03, lng: 7.94 } });
    expect(full.points).toHaveLength(3);
    expect(full.error).toBe("A road can have up to 3 points.");
  });

  it("refuses a GPS point that isn't accurate enough", () => {
    const s = reduce(initialEditor(), { type: "add", point: { lat: 5.03, lng: 7.92, accuracy_m: 45 } });
    expect(s.points).toEqual([]);
    expect(s.error).toMatch("±45 m");
    const ok = reduce(s, { type: "add", point: { lat: 5.03, lng: 7.92, accuracy_m: 8 } });
    expect(ok.points).toHaveLength(1);
    expect(ok.error).toBeNull();
  });

  it("keeps one pin for areas and landmarks, and clears the shape when switching to or from a road", () => {
    let s = run(initialEditor({ name: "St Luke's", kind: "landmark" }), { type: "add", point: { lat: 1, lng: 1 } }, { type: "add", point: { lat: 2, lng: 2 } });
    expect(s.points).toEqual([{ lat: 2, lng: 2 }]);
    expect(canSave(s)).toBe(true);
    s = reduce(s, { type: "kind", kind: "area" });
    expect(s.points).toHaveLength(1);
    s = reduce(s, { type: "kind", kind: "road" });
    expect(s.points).toEqual([]);
  });

  it("moves a dragged point and measures the line", () => {
    const s = run(
      initialEditor(),
      { type: "add", point: { lat: 5.0, lng: 7.0 } },
      { type: "add", point: { lat: 5.0, lng: 7.001 } },
      { type: "move", index: 1, point: { lat: 5.0, lng: 7.004 } },
    );
    expect(Math.round(lineLengthM(s.points))).toBeGreaterThan(440);
    expect(Math.round(lineLengthM(s.points))).toBeLessThan(446);
    expect(formatLength(443)).toBe("443 m");
    expect(formatLength(920)).toBe("920 m");
    expect(formatLength(1250)).toBe("1.3 km");
  });

  it("reads GeoJSON back into points", () => {
    expect(pointsFromGeometry({ type: "Point", coordinates: [7.9, 5.0] })).toEqual([{ lat: 5.0, lng: 7.9 }]);
    expect(pointsFromGeometry({ type: "LineString", coordinates: [[7.9, 5.0], [7.91, 5.01]] })).toHaveLength(2);
  });
});
