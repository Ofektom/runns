import type { Metadata } from "next";
import { Suspense } from "react";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { ChatScreen } from "@/components/app/screens/chat-screen";

export const metadata: Metadata = { title: "Chat", robots: { index: false, follow: false } };

export default function ChatPage() {
  return (
    <Suspense fallback={<RunnsLoader size={28} />}>
      <ChatScreen />
    </Suspense>
  );
}
