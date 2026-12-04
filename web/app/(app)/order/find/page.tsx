import type { Metadata } from "next";

import { TopBar } from "@/components/app/top-bar";
import { FindScreen } from "@/components/order/find-screen";

export const metadata: Metadata = { title: "Your orders" };

export default function FindPage() {
  return (
    <>
      <TopBar back="/order" title="Your orders" />
      <main id="app-main" className="flex flex-1 flex-col px-4 pb-6">
        <FindScreen />
      </main>
    </>
  );
}
