"use client";

import { Mic, Square } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { haptics } from "@/lib/app/haptics";
import { cn } from "@/lib/utils";

const ENCODER = "/vendor/opus-recorder/encoderWorker.min.js";

type Recorder = import("opus-recorder").default;

export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/**
 * Records Ogg/Opus in the browser (the only audio the API accepts) with a visible timer and
 * stops by itself at `maxSeconds`. Renders as a big tile (list step) or a round button (chat).
 */
export function VoiceRecorder({
  maxSeconds,
  disabled,
  onRecorded,
  variant = "tile",
  label = "Voice note",
  className,
}: {
  maxSeconds: number;
  disabled?: boolean;
  onRecorded: (audio: Blob, seconds: number) => void;
  variant?: "tile" | "round" | "row";
  label?: string;
  className?: string;
}) {
  const recorder = useRef<Recorder | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const elapsed = useRef(0);
  const [seconds, setSeconds] = useState(0);
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [supported, setSupported] = useState(true);

  useEffect(() => {
    import("opus-recorder")
      .then(({ default: R }) => setSupported(R.isRecordingSupported()))
      .catch(() => setSupported(false));
    return () => {
      if (timer.current) clearInterval(timer.current);
      recorder.current?.close();
    };
  }, []);

  async function start() {
    setError(null);
    haptics.tap();
    try {
      const { default: R } = await import("opus-recorder");
      const rec = new R({ encoderPath: ENCODER, numberOfChannels: 1, encoderSampleRate: 16000, encoderApplication: 2048 });
      rec.ondataavailable = (data) => onRecorded(new Blob([data as BlobPart], { type: "audio/ogg" }), elapsed.current);
      await rec.start();
      recorder.current = rec;
      elapsed.current = 0;
      setSeconds(0);
      setRecording(true);
      timer.current = setInterval(() => {
        elapsed.current += 1;
        setSeconds(elapsed.current);
        if (elapsed.current >= maxSeconds) void stop();
      }, 1000);
    } catch {
      setError("We couldn't use your microphone. Allow microphone access, or type instead.");
    }
  }

  async function stop() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    setRecording(false);
    haptics.success();
    await recorder.current?.stop();
  }

  if (!supported) return null;
  const limit = maxSeconds >= 60 ? `${Math.round(maxSeconds / 60)} minute${maxSeconds >= 120 ? "s" : ""}` : `${maxSeconds} seconds`;
  let body: ReactNode;
  if (variant === "round") {
    body = (
      <button
        type="button"
        aria-label={recording ? `Stop recording, ${clock(seconds)}` : label}
        disabled={disabled}
        onClick={() => void (recording ? stop() : start())}
        className={cn(
          "flex size-12 shrink-0 items-center justify-center rounded-full text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 disabled:opacity-50",
          recording ? "bg-critical" : "bg-primary",
        )}
      >
        {recording ? <Square aria-hidden="true" className="size-5" /> : <Mic aria-hidden="true" className="size-5" />}
      </button>
    );
  } else {
    body = (
      <button
        type="button"
        disabled={disabled}
        onClick={() => void (recording ? stop() : start())}
        className={cn(
          "flex w-full items-center justify-center gap-1 rounded-[14px] border bg-card text-[13px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50",
          variant === "tile" ? "min-h-[76px] flex-col" : "min-h-12 px-4",
          recording ? "border-critical text-critical" : "border-line-strong text-ink",
        )}
      >
        {recording ? <Square aria-hidden="true" className="size-6" /> : <Mic aria-hidden="true" className="size-6" />}
        {recording ? (
          <span>
            Stop · <span className="tabular-nums" aria-live="polite">{clock(seconds)}</span>
          </span>
        ) : (
          label
        )}
      </button>
    );
  }
  return (
    <div className={className}>
      {body}
      {error ? (
        <p role="alert" className="mt-1 text-xs text-critical">
          {error}
        </p>
      ) : variant === "row" ? (
        <p className="mt-1 text-xs text-muted">English, up to {limit}.</p>
      ) : null}
    </div>
  );
}
