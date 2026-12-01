import { FullPageLoader } from "@/components/brand/runns-loader";

// The in-app PWA splash: green like the manifest background, so a launch reads green → green → app.
export default function AgentLoading() {
  return <FullPageLoader tone="dark" />;
}
