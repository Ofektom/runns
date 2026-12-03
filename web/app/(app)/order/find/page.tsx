import type { Metadata } from "next";

import { TopBar } from "@/components/app/top-bar";
import { FindScreen } from "@/components/order/find-screen";

export const metadata: Metadata = { title: "Find my order" };

export default function FindPage() {
  return (
    <>
      <TopBar back="/order" title="Find my order" />
      <main id="app-main" className="flex flex-1 flex-col px-4 pb-6">
        <FindScreen />
      </main>
    </>
  );
}
