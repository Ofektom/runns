"use client";

import { Image as ImageIcon, Type, X, Zap, ZapOff } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { IconButton } from "@/components/app/icon-button";
import { MAX_FILE_BYTES } from "@/components/app/screens/list-screen";
import { readProblem, useReadList } from "@/components/app/screens/use-read-list";
import { haptics } from "@/lib/app/haptics";
import { go } from "@/lib/app/transitions";


/** The camera frame as a JPEG (the server downscales again and strips metadata). */
function capture(video: HTMLVideoElement): Promise<Blob | null> {
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 2000 / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d")?.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
}

/**
 * customer-scan: the rear camera with a frame to fit the list, capture, gallery and "Type
 * instead". When the camera can't be used (no permission, no camera, old browser) it falls
 * back to the phone's own camera picker (input capture="environment").
 */
export function ScanScreen() {
  const router = useRouter();
  const read = useReadList();
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const native = useRef<HTMLInputElement>(null);
  const [live, setLive] = useState<"starting" | "on" | "off">("starting");
  const [torch, setTorch] = useState<boolean | null>(null); // null: no torch on this phone
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stopped = false;
    async function start() {
      if (!navigator.mediaDevices?.getUserMedia) {
        setLive("off");
        return;
      }
      try {
        const s = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } },
          audio: false,
        });
        if (stopped) {
          s.getTracks().forEach((t) => t.stop());
          return;
        }
        stream.current = s;
        if (video.current) {
          video.current.srcObject = s;
          await video.current.play().catch(() => undefined);
        }
        const track = s.getVideoTracks()[0];
        const caps = track?.getCapabilities?.() as { torch?: boolean } | undefined;
        setTorch(caps?.torch ? false : null);
        setLive("on");
      } catch {
        setLive("off");
      }
    }
    void start();
    return () => {
      stopped = true;
      stream.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  async function toggleTorch() {
    const track = stream.current?.getVideoTracks()[0];
    if (!track || torch === null) return;
    try {
      await track.applyConstraints({ advanced: [{ torch: !torch } as MediaTrackConstraintSet] });
      setTorch(!torch);
    } catch {
      setTorch(null);
    }
  }

  async function shoot() {
    if (!video.current || live !== "on") {
      native.current?.click();
      return;
    }
    haptics.tap();
    const blob = await capture(video.current);
    if (blob) read.mutate({ kind: "file", file: blob });
  }

  function picked(event: React.ChangeEvent<HTMLInputElement>) {
    const f = event.target.files?.[0];
    event.target.value = "";
    if (!f) return;
    if (f.size > MAX_FILE_BYTES) {
      setError("That file is over 10 MB. Try a smaller photo.");
      return;
    }
    setError(null);
    read.mutate({ kind: "file", file: f });
  }

  const problem = read.isError ? readProblem(read.error) : null;
  return (
    <div className="flex min-h-dvh flex-1 flex-col bg-[#121a19] text-white">
      <header className="safe-top flex min-h-[60px] items-center gap-2 px-4 py-2.5">
        <IconButton label="Close" className="bg-white/10 text-white shadow-none" onClick={() => go(router, "/order", "back")}>
          <X aria-hidden="true" className="size-6" />
        </IconButton>
        <h1 className="ml-1 font-heading text-xl font-semibold">Scan your list</h1>
        <span className="flex-1" />
        {torch !== null ? (
          <IconButton
            label={torch ? "Turn the light off" : "Turn the light on"}
            aria-pressed={torch}
            className="bg-white/10 text-white shadow-none"
            onClick={() => void toggleTorch()}
          >
            {torch ? <ZapOff aria-hidden="true" className="size-5" /> : <Zap aria-hidden="true" className="size-5" />}
          </IconButton>
        ) : null}
      </header>
      <main id="app-main" className="flex flex-1 flex-col items-center gap-5 px-7 pt-4 pb-6">
        <div className="relative aspect-[3/4] w-full overflow-hidden rounded-3xl bg-[#2a3432]">
          <video ref={video} playsInline muted className="h-full w-full object-cover" aria-label="Camera preview" />
          {live === "off" ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 p-6 text-center">
              <p className="text-sm">We can&apos;t use the camera here. Take a photo with your phone&apos;s camera instead.</p>
              <button type="button" className="min-h-11 rounded-xl bg-white px-4 font-semibold text-ink" onClick={() => native.current?.click()}>
                Open camera
              </button>
            </div>
          ) : null}
          <span aria-hidden="true" className="pointer-events-none absolute inset-6 rounded-xl border-[3px] border-white/90 [mask:linear-gradient(#000_0_0)_top/100%_3px_no-repeat,linear-gradient(#000_0_0)_bottom/100%_3px_no-repeat]" />
          <span aria-hidden="true" className="scanline pointer-events-none absolute inset-x-6 top-6 h-0.5 bg-bright shadow-[0_0_12px_#25d366]" />
          {read.isPending ? (
            <div role="status" className="absolute inset-0 flex items-center justify-center bg-black/50 text-base font-semibold">
              Reading your list…
            </div>
          ) : null}
        </div>
        <p className="text-center text-[15px] text-white/90">Fit the whole list in the frame. Good light helps.</p>
        {problem || error ? (
          <p role="alert" className="rounded-xl bg-warning-bg px-3 py-2 text-center text-sm text-warning">
            {error ?? (problem?.unclear ? "We couldn't read this clearly. Retake it in good light, or type your list." : problem?.message)}
          </p>
        ) : null}
        <span className="flex-1" />
        <div className="safe-bottom flex w-full items-center justify-between px-4">
          <IconButton label="Choose from gallery" className="size-14 bg-white/10 text-white shadow-none" onClick={() => gallery.current?.click()}>
            <ImageIcon aria-hidden="true" className="size-6" />
          </IconButton>
          <button
            type="button"
            aria-label="Take photo"
            disabled={read.isPending}
            onClick={() => void shoot()}
            className="flex size-20 items-center justify-center rounded-full border-4 border-white focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-bright disabled:opacity-50"
          >
            <span className="size-[60px] rounded-full bg-white" />
          </button>
          <IconButton label="Type instead" className="size-14 bg-white/10 text-white shadow-none" onClick={() => go(router, "/order#type", "back")}>
            <Type aria-hidden="true" className="size-6" />
          </IconButton>
        </div>
        <input ref={gallery} type="file" accept="image/*,application/pdf" className="sr-only" tabIndex={-1} aria-label="Photo from gallery" onChange={picked} />
        <input ref={native} type="file" accept="image/*" capture="environment" className="sr-only" tabIndex={-1} aria-label="Take a photo" onChange={picked} />
      </main>
    </div>
  );
}
