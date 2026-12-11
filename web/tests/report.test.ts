import { describe, expect, it } from "vitest";

import { MAX_PHOTOS, canSend, claimedKobo, emptyReport, reportReducer, toRequest, type ReportState } from "@/lib/order/report";

const ITEMS = [
  { item_id: "rice", cost_kobo: 960_000 },
  { item_id: "pepper", cost_kobo: 370_000 },
];

describe("report a problem form", () => {
  it("needs an item and a photo before it can be sent", () => {
    let s: ReportState = emptyReport;
    expect(canSend(s)).toBe(false);
    s = reportReducer(s, { type: "toggle", itemId: "pepper" });
    expect(canSend(s)).toBe(false);
    s = reportReducer(s, { type: "photo", mediaId: "m1" });
    expect(canSend(s)).toBe(true);
    s = reportReducer(s, { type: "removePhoto", mediaId: "m1" });
    expect(canSend(s)).toBe(false);
  });

  it("picks an item as spoiled by default, changes its reason, and unpicks it", () => {
    let s = reportReducer(emptyReport, { type: "toggle", itemId: "rice" });
    expect(s.picked).toEqual({ rice: "spoiled" });
    s = reportReducer(s, { type: "reason", itemId: "rice", reason: "short_quantity" });
    expect(s.picked).toEqual({ rice: "short_quantity" });
    expect(reportReducer(s, { type: "reason", itemId: "pepper", reason: "wrong_item" })).toBe(s); // not picked
    s = reportReducer(s, { type: "toggle", itemId: "rice" });
    expect(s.picked).toEqual({});
  });

  it("shows at most the picked items' cost and builds the request", () => {
    let s = reportReducer(emptyReport, { type: "toggle", itemId: "pepper" });
    s = reportReducer(s, { type: "photo", mediaId: "m1" });
    s = reportReducer(s, { type: "note", text: "  soft  " });
    expect(claimedKobo(s, ITEMS)).toBe(370_000);
    expect(toRequest(s)).toEqual({ items: [{ item_id: "pepper", reason: "spoiled" }], photo_media_ids: ["m1"], note: "soft" });
    expect(toRequest(reportReducer(s, { type: "note", text: " " })).note).toBeNull();
  });

  it("keeps at most five photos, each once", () => {
    let s = emptyReport;
    for (const id of ["a", "a", "b", "c", "d", "e", "f"]) s = reportReducer(s, { type: "photo", mediaId: id });
    expect(s.photos).toEqual(["a", "b", "c", "d", "e"]);
    expect(s.photos).toHaveLength(MAX_PHOTOS);
  });
});
