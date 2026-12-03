"use client";

import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import type { ParseResult } from "@/lib/api/types";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";
import { ApiError, parseImage, parseText, parseVoice, settleParse } from "@/lib/order/api";
import { fromRow, getDraft, setDraft } from "@/lib/order/draft";

export type ReadInput = { kind: "text"; text: string } | { kind: "voice"; audio: Blob } | { kind: "file"; file: Blob };

/** A read that went wrong, in words for the customer. `unclear`: offer Retake or Type it. */
export function readProblem(error: unknown): { message: string; unclear: boolean } {
  if (error instanceof ApiError) {
    if (error.reason === "unclear") return { message: "We couldn't read this clearly.", unclear: true };
    if (error.status === 413) return { message: "That file is over 10 MB. Try a smaller photo.", unclear: false };
    if (error.status === 415) return { message: "Send a photo (JPEG, PNG, WebP or HEIC) or a PDF.", unclear: false };
    if (error.status === 503) return { message: error.message || "That isn't available right now. Please type your list.", unclear: false };
    return { message: error.message, unclear: false };
  }
  return { message: "We couldn't read your list. Check your connection and try again.", unclear: false };
}

/** Read a typed, spoken, photographed or attached list, keep the items, go to step "items". */
export function useReadList() {
  const router = useRouter();
  return useMutation({
    mutationFn: async (input: ReadInput): Promise<ParseResult> => {
      const near = getDraft().delivery;
      const first =
        input.kind === "text"
          ? await parseText(input.text, near)
          : input.kind === "voice"
            ? await parseVoice(input.audio, near)
            : await parseImage(input.file, near);
      return settleParse(first);
    },
    onSuccess: (result, input) => {
      const items = result.rows.map(fromRow);
      const source = input.kind === "text" ? "text" : input.kind === "voice" ? "voice" : result.source === "pdf" ? "pdf" : "photo";
      setDraft((d) => ({
        items,
        readSource: source,
        listText: input.kind === "text" ? input.text : result.transcript ? result.transcript : d.listText,
      }));
      haptics.success();
      go(router, "/order/items");
    },
    onError: () => haptics.warn(),
  });
}
