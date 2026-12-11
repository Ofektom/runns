import type { Metadata, Viewport } from "next";
import { Gluten, Inter, Space_Grotesk } from "next/font/google";

import { Providers } from "@/components/providers";
import "./globals.css";

const inter = Inter({ variable: "--font-inter", subsets: ["latin", "latin-ext"], display: "swap" });
const spaceGrotesk = Space_Grotesk({
  variable: "--font-space-grotesk",
  subsets: ["latin", "latin-ext"],
  weight: ["500", "600", "700"],
  display: "swap",
});
// Gluten 700 is for the wordmark only (docs/wireframes/BRAND.md).
const gluten = Gluten({ variable: "--font-gluten", subsets: ["latin"], weight: "700", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Runns", template: "%s · Runns" },
  description: "Your open-market shopper on WhatsApp, in Nigeria.",
};

export const viewport: Viewport = {
  themeColor: "#075E54",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${inter.variable} ${spaceGrotesk.variable} ${gluten.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
