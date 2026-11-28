import type { Metadata } from "next";

import { SignInFlow } from "@/components/admin/sign-in-flow";
import { LogoTile, Wordmark } from "@/components/brand/wordmark";

export const metadata: Metadata = { title: "Sign in" };

export default function SignInPage() {
  return (
    <main className="flex flex-1 items-center justify-center px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-3">
          <LogoTile size={40} />
          <Wordmark size={30} />
        </div>
        <SignInFlow />
      </div>
    </main>
  );
}
