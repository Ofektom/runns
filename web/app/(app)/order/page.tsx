import type { Metadata } from "next";

import { ListScreen } from "@/components/app/screens/list-screen";

export const metadata: Metadata = { title: "Your list" };

export default function ListPage() {
  return <ListScreen />;
}
