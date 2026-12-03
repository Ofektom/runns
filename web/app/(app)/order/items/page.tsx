import type { Metadata } from "next";

import { ItemsScreen } from "@/components/app/screens/items-screen";

export const metadata: Metadata = { title: "Your list" };

export default function ItemsPage() {
  return <ItemsScreen />;
}
