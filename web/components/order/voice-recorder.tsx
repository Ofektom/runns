"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";

const ENCODER = "/vendor/opus-recorder/encoderWorker.min.js";

type Recorder = import("opus-recorder").default;

/**
 * Records a voice note as Ogg/Opus in the browser (the only audio the API accepts), with a
 * visible timer, and stops by itself at `maxSeconds`.
 */
export function VoiceRecorder({
  maxSeconds,
  disabled,
  onRecorded,
}: {
  maxSeconds: number;
  disabled?: boolean;
  onRecorded: (audio: Blob) => void;
}) {
  const recorder = useRef<Recorder | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [supported, setSupported] = useState(true);

  useEffect(() => {
    import("opus-recorder").then(({ default: R }) => setSupported(R.isRecordingSupported())).catch(() => setSupported(false));
    return () => {
      if (timer.current) clearInterval(timer.current);
      recorder.current?.close();
    };
  }, []);

  async function start() {
    setError(null);
    try {
      const { default: R } = await import("opus-recorder");
      const rec = new R({ encoderPath: ENCODER, numberOfChannels: 1, encoderSampleRate: 16000, encoderApplication: 2048 });
      rec.ondataavailable = (data) => onRecorded(new Blob([data as BlobPart], { type: "audio/ogg" }));
      await rec.start();
      recorder.current = rec;
      setSeconds(0);
      setRecording(true);
      timer.current = setInterval(() => {
        setSeconds((s) => {
          if (s + 1 >= maxSeconds) void stop();
          return s + 1;
        });
      }, 1000);
    } catch {
      setError("We couldn't use your microphone. Allow microphone access, or type your list.");
    }
  }

  async function stop() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    setRecording(false);
    await recorder.current?.stop();
  }

  if (!supported) return null;
  const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return (
    <div>
      {recording ? (
        <Button type="button" variant="outline" className="h-11 w-full border-critical text-critical" onClick={() => void stop()}>
          <span aria-hidden="true" className="size-2.5 animate-pulse rounded-full bg-critical" />
          Stop · <span aria-live="polite" className="tabular-nums">{clock}</span>
        </Button>
      ) : (
        <Button type="button" variant="outline" className="h-11 w-full" disabled={disabled} onClick={() => void start()}>
          Voice note
        </Button>
      )}
      <p className="mt-1 text-xs text-muted">
        Voice notes in English, up to {Math.round(maxSeconds / 60)} minutes.
      </p>
      {error ? <p role="alert" className="mt-1 text-xs text-critical">{error}</p> : null}
    </div>
  );
}
