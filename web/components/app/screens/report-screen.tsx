"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, ChevronLeft, X } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useReducer, useRef } from "react";

import { IconButton } from "@/components/app/icon-button";
import { Skeleton } from "@/components/app/skeleton";
import { ctaClass, ghostClass } from "@/components/app/sticky-cta";
import { go } from "@/lib/app/transitions";
import { formatNaira } from "@/lib/money";
import { getReportOptions, sendReport, uploadReportPhoto } from "@/lib/order/api";
import { MAX_PHOTOS, REASONS, canSend, claimedKobo, emptyReport, reportReducer, toRequest } from "@/lib/order/report";
import { cn } from "@/lib/utils";

function lagosTime(iso: string): string {
  return new Intl.DateTimeFormat("en-NG", { timeZone: "Africa/Lagos", hour: "numeric", minute: "2-digit" }).format(new Date(iso));
}

/** Report a problem with bought items (4B §3.9): camera photos only, no file picker. */
export function ReportScreen() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const client = useQueryClient();
  const options = useQuery({ queryKey: ["report-options", token], queryFn: () => getReportOptions(token), staleTime: 0 });
  const [state, dispatch] = useReducer(reportReducer, emptyReport);
  const camera = useRef<HTMLInputElement>(null);
  const photo = useMutation({
    mutationFn: (file: Blob) => uploadReportPhoto(token, file),
    onSuccess: (r) => dispatch({ type: "photo", mediaId: r.media_id }),
  });
  const send = useMutation({
    mutationFn: () => sendReport(token, toRequest(state)),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["tracking", token] });
      void client.invalidateQueries({ queryKey: ["report", token] });
      go(router, `/o/${token}`, "back");
    },
  });
  const o = options.data;
  const back = () => go(router, `/o/${token}`, "back");

  return (
    <div className="flex min-h-dvh flex-1 flex-col bg-ground">
      <header className="safe-top flex items-center gap-2 px-4 pt-2.5">
        <IconButton label="Back to your order" onClick={back}>
          <ChevronLeft aria-hidden="true" className="size-6" />
        </IconButton>
        <h1 className="font-heading text-xl font-semibold">Report a problem</h1>
      </header>
      <main id="app-main" className="mx-auto flex w-full max-w-md flex-1 flex-col gap-5 px-5 py-4">
        {!o ? (
          <Skeleton className="h-40" />
        ) : o.stage === null ? (
          <>
            <p className="text-ink">This order can&apos;t have a problem reported now. Chat with us on WhatsApp if you need help.</p>
            <Link className={ghostClass} href={`/o/${token}`}>
              Back to your order
            </Link>
          </>
        ) : (
          <>
            <p className="text-[15px] text-ink">
              Tell us which items had a problem and take a photo.
              {o.until && o.stage === "after_delivery" ? ` You can report until ${lagosTime(o.until)}.` : ""}
            </p>

            <section aria-labelledby="report-items" className="flex flex-col gap-2">
              <h2 id="report-items" className="font-semibold">
                Which items?
              </h2>
              {o.items.length === 0 ? <p className="text-sm text-muted">No bought items to report.</p> : null}
              {o.items.map((item) => {
                const reason = state.picked[item.item_id];
                return (
                  <div key={item.item_id} className={cn("rounded-2xl border bg-card p-3", reason ? "border-primary" : "border-line")}>
                    <label className="flex min-h-11 items-center gap-3">
                      <input
                        type="checkbox"
                        className="size-5 accent-primary"
                        checked={Boolean(reason)}
                        onChange={() => dispatch({ type: "toggle", itemId: item.item_id })}
                      />
                      <span className="flex-1 text-ink">{item.name}</span>
                      <span className="text-sm text-muted">{formatNaira(item.cost_kobo)}</span>
                    </label>
                    {reason ? (
                      <div role="radiogroup" aria-label={`What was wrong with ${item.name}`} className="mt-2 flex flex-wrap gap-2">
                        {REASONS.map((r) => (
                          <button
                            key={r.value}
                            type="button"
                            role="radio"
                            aria-checked={reason === r.value}
                            className={cn(
                              "min-h-10 rounded-full border px-3 text-sm font-semibold",
                              reason === r.value ? "border-primary bg-primary text-white" : "border-line-strong bg-card text-ink",
                            )}
                            onClick={() => dispatch({ type: "reason", itemId: item.item_id, reason: r.value })}
                          >
                            {r.label}
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </section>

            <section aria-labelledby="report-photos" className="flex flex-col gap-2">
              <h2 id="report-photos" className="font-semibold">
                Photos
              </h2>
              <div className="flex flex-wrap gap-2">
                {state.photos.map((id, n) => (
                  <span key={id} className="inline-flex min-h-10 items-center gap-1 rounded-full bg-mint px-3 text-sm font-semibold text-ink">
                    Photo {n + 1}
                    <button type="button" aria-label={`Remove photo ${n + 1}`} className="p-1" onClick={() => dispatch({ type: "removePhoto", mediaId: id })}>
                      <X aria-hidden="true" className="size-4" />
                    </button>
                  </span>
                ))}
              </div>
              {state.photos.length < MAX_PHOTOS ? (
                <button type="button" className={ghostClass} disabled={photo.isPending} onClick={() => camera.current?.click()}>
                  <Camera aria-hidden="true" className="size-5" /> {photo.isPending ? "Uploading…" : "Take a photo"}
                </button>
              ) : null}
              <input
                ref={camera}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                capture="environment"
                className="sr-only"
                tabIndex={-1}
                aria-label="Photo of the problem"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) photo.mutate(f);
                }}
              />
              {photo.isError ? (
                <p role="alert" className="text-sm text-critical">
                  {photo.error.message}
                </p>
              ) : null}
            </section>

            <label className="flex flex-col gap-2">
              <span className="font-semibold">Anything else? (optional)</span>
              <textarea
                className="min-h-24 rounded-2xl border border-line-strong bg-card p-3 text-ink"
                maxLength={1000}
                value={state.note}
                onChange={(e) => dispatch({ type: "note", text: e.target.value })}
              />
            </label>

            {Object.keys(state.picked).length ? (
              <p className="rounded-2xl bg-card px-4 py-3 text-[15px] text-ink" role="status">
                You can get back up to {formatNaira(claimedKobo(state, o.items))}.
              </p>
            ) : null}
            {!o.reviewed_now ? <p className="text-sm text-muted">We&apos;ll look at this from {o.review_from.replace(/^0/, "")} am.</p> : null}
            {send.isError ? (
              <p role="alert" className="text-sm text-critical">
                {send.error.message}
              </p>
            ) : null}
            <button type="button" className={ctaClass} disabled={!canSend(state) || send.isPending} onClick={() => send.mutate()}>
              Send report
            </button>
          </>
        )}
      </main>
    </div>
  );
}
