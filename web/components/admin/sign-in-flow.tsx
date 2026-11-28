"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useRouter } from "next/navigation";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp";
import { Label } from "@/components/ui/label";
import { useAuth, type LoginStep } from "@/lib/auth/auth-context";

const credentialsSchema = z.object({
  email: z.email("Enter a valid email address."),
  password: z.string().min(1, "Enter your password."),
});
type Credentials = z.infer<typeof credentialsSchema>;

export function SignInFlow() {
  const { status, login, verifyTotp } = useAuth();
  const router = useRouter();
  const [step, setStep] = useState<LoginStep | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (status === "signed-in") router.replace("/admin");
  }, [status, router]);

  if (step) {
    return (
      <TotpStep
        step={step}
        error={error}
        onBack={() => {
          setStep(null);
          setError(null);
        }}
        onSubmit={async (code) => {
          setError(null);
          try {
            await verifyTotp(step.challenge_token, code);
            router.replace("/admin");
          } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
          }
        }}
      />
    );
  }

  return (
    <CredentialsStep
      error={error}
      onSubmit={async (values) => {
        setError(null);
        try {
          setStep(await login(values.email, values.password));
        } catch (e) {
          setError(e instanceof Error ? e.message : String(e));
        }
      }}
    />
  );
}

function FormError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" data-testid="form-error" className="rounded-lg bg-critical-bg px-3 py-2 text-sm text-critical">
      {message}
    </p>
  );
}

function CredentialsStep({ error, onSubmit }: { error: string | null; onSubmit: (v: Credentials) => Promise<void> }) {
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<Credentials>({ resolver: zodResolver(credentialsSchema) });

  return (
    <Card>
      <h1 className="mb-1 text-xl font-semibold">Admin sign in</h1>
      <p className="mb-5 text-sm text-muted">Use your Runns admin email and password.</p>
      <form className="space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            type="email"
            autoComplete="username"
            aria-invalid={!!errors.email}
            {...register("email")}
          />
          {errors.email && <p className="text-sm text-critical">{errors.email.message}</p>}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="password">Password</Label>
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            aria-invalid={!!errors.password}
            {...register("password")}
          />
          {errors.password && <p className="text-sm text-critical">{errors.password.message}</p>}
        </div>
        <FormError message={error} />
        <Button type="submit" className="w-full" disabled={isSubmitting}>
          {isSubmitting ? "Checking…" : "Continue"}
        </Button>
      </form>
    </Card>
  );
}

function TotpStep({
  step,
  error,
  onBack,
  onSubmit,
}: {
  step: LoginStep;
  error: string | null;
  onBack: () => void;
  onSubmit: (code: string) => Promise<void>;
}) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const enrolling = step.next === "enrol";

  const submit = async (value: string) => {
    if (value.length !== 6 || busy) return;
    setBusy(true);
    try {
      await onSubmit(value);
    } finally {
      setBusy(false);
      setCode("");
    }
  };

  return (
    <Card>
      <h1 className="mb-1 text-xl font-semibold">{enrolling ? "Set up two-step sign-in" : "Enter your code"}</h1>
      <p className="mb-5 text-sm text-muted">
        {enrolling
          ? "Scan this QR code with an authenticator app (Google Authenticator, 1Password, Authy), then enter the 6-digit code it shows."
          : "Open your authenticator app and enter the 6-digit code for Runns Admin."}
      </p>
      {enrolling && step.otpauth_uri && (
        <div className="mb-5 flex justify-center rounded-lg bg-ground p-4" data-testid="totp-qr">
          <QRCodeSVG value={step.otpauth_uri} size={168} bgColor="#F7F6F1" fgColor="#17201B" />
        </div>
      )}
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          void submit(code);
        }}
      >
        <div className="flex justify-center">
          <InputOTP
            maxLength={6}
            value={code}
            onChange={setCode}
            onComplete={(v: string) => void submit(v)}
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            aria-label="6-digit code"
          >
            <InputOTPGroup>
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <InputOTPSlot key={i} index={i} />
              ))}
            </InputOTPGroup>
          </InputOTP>
        </div>
        <FormError message={error} />
        <Button type="submit" className="w-full" disabled={busy || code.length !== 6}>
          {busy ? "Verifying…" : "Sign in"}
        </Button>
        <Button type="button" variant="ghost" className="w-full" onClick={onBack}>
          Back
        </Button>
      </form>
    </Card>
  );
}
