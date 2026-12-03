import type { Metadata, Viewport } from "next";

import { AppFrame } from "@/components/app/app-frame";
import { AppServiceWorker } from "@/components/app/service-worker";

export const metadata: Metadata = {
  manifest: "/app.webmanifest",
  appleWebApp: { capable: true, title: "Runns", statusBarStyle: "default" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#F7F6F1",
  viewportFit: "cover", // safe-area insets on notched phones
  width: "device-width",
  initialScale: 1,
};

/** The customer app: never the website's header or footer. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <AppFrame>
      {children}
      <AppServiceWorker />
    </AppFrame>
  );
}
