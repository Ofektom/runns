import type { Metadata } from "next";

import { SiteFooter } from "@/components/site/site-footer";
import { siteUrl } from "@/lib/site";

export const metadata: Metadata = {
  metadataBase: siteUrl(),
  manifest: "/app.webmanifest", // installing from the website installs the customer app
  openGraph: { siteName: "Runns", locale: "en_NG", type: "website" },
  twitter: { card: "summary_large_image" },
};

/** The website: each page renders the shared SiteHeader; the footer is here. */
export default function SiteLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-dvh flex-1 flex-col bg-ground">
      {children}
      <SiteFooter />
    </div>
  );
}
