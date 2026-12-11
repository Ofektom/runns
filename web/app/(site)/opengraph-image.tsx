import { ImageResponse } from "next/og";

export const alt = "Your market runs, done for you";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

/** One Open Graph card for the website: the wordmark colours and the headline. */
export default function OpenGraphImage() {
  return new ImageResponse(
    (
      <div style={{ width: "100%", height: "100%", display: "flex", flexDirection: "column", justifyContent: "center", padding: 80, background: "#075E54", color: "#FBF8F0" }}>
        <div style={{ display: "flex", fontSize: 96, fontWeight: 700, letterSpacing: 2 }}>
          {["r", "u", "n"].map((l, i) => (
            <span key={i}>{l}</span>
          ))}
          <span style={{ color: "#25D366" }}>n</span>
          <span>s</span>
        </div>
        <div style={{ display: "flex", marginTop: 40, fontSize: 64, fontWeight: 700, lineHeight: 1.1 }}>
          <p style={{ margin: 0 }}>
            Your market&nbsp;<span style={{ fontStyle: "italic", color: "#F7CE70" }}>runs</span>, done for you
          </p>
        </div>
        <div style={{ marginTop: 28, fontSize: 32, opacity: 0.9 }}>Market shopping and delivery in Nigeria. No sign-up.</div>
      </div>
    ),
    size,
  );
}
