import type { Metadata } from "next";

import { PlacesAdmin } from "@/components/admin/places";

export const metadata: Metadata = { title: "Places" };

export default function PlacesPage() {
  return <PlacesAdmin />;
}
