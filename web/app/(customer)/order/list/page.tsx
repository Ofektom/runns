import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { ListScreen } from "@/components/order/list-screen";

export const metadata: Metadata = { title: "Your list" };

export default function ListPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <ListScreen />
    </Suspense>
  );
}
