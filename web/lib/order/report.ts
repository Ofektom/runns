/** The "Report a problem" form (Phase 4B §3.9): pick bought items with a reason each, at
 * least one camera photo, an optional note. Pure, so it is tested without a browser. */

import type { ReportReason } from "@/lib/order/api";

export const REASONS: Array<{ value: ReportReason; label: string }> = [
  { value: "spoiled", label: "Spoiled or bad" },
  { value: "wrong_item", label: "Wrong item" },
  { value: "short_quantity", label: "Less than I paid for" },
];

export const MAX_PHOTOS = 5;

export type ReportState = {
  picked: Record<string, ReportReason>; // item id -> reason
  photos: string[]; // uploaded media ids, in order
  note: string;
};

export type ReportAction =
  | { type: "toggle"; itemId: string }
  | { type: "reason"; itemId: string; reason: ReportReason }
  | { type: "photo"; mediaId: string }
  | { type: "removePhoto"; mediaId: string }
  | { type: "note"; text: string };

export const emptyReport: ReportState = { picked: {}, photos: [], note: "" };

export function reportReducer(state: ReportState, action: ReportAction): ReportState {
  switch (action.type) {
    case "toggle": {
      const picked = { ...state.picked };
      if (picked[action.itemId]) delete picked[action.itemId];
      else picked[action.itemId] = "spoiled";
      return { ...state, picked };
    }
    case "reason":
      if (!state.picked[action.itemId]) return state;
      return { ...state, picked: { ...state.picked, [action.itemId]: action.reason } };
    case "photo":
      if (state.photos.length >= MAX_PHOTOS || state.photos.includes(action.mediaId)) return state;
      return { ...state, photos: [...state.photos, action.mediaId] };
    case "removePhoto":
      return { ...state, photos: state.photos.filter((m) => m !== action.mediaId) };
    case "note":
      return { ...state, note: action.text.slice(0, 1000) };
  }
}

/** The most that can come back: the picked items' cost (what the agent paid). */
export function claimedKobo(state: ReportState, items: Array<{ item_id: string; cost_kobo: number }>): number {
  return items.reduce((sum, i) => sum + (state.picked[i.item_id] ? i.cost_kobo : 0), 0);
}

export function canSend(state: ReportState): boolean {
  return Object.keys(state.picked).length > 0 && state.photos.length > 0;
}

export function toRequest(state: ReportState) {
  return {
    items: Object.entries(state.picked).map(([item_id, reason]) => ({ item_id, reason })),
    photo_media_ids: state.photos,
    note: state.note.trim() || null,
  };
}
