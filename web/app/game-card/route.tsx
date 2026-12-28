import { ImageResponse } from "next/og";

import { GAME_NAME } from "@/lib/site";

// The daily game's link preview: its name beside the painted half court (components/shots/court.tsx).
const COURT = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-5 -5 510 480"><rect width="500" height="470" fill="#1b6a4e"/><path d="M0 0V255A322 322 0 0 0 500 255V0Z" fill="#2f8a68"/><path d="M30 0V141A237.5 237.5 0 0 0 470 141V0Z" fill="#e8674a"/><rect x="170" width="160" height="190" fill="#ffc83d"/><g fill="none" stroke="#fff" stroke-width="5"><rect width="500" height="470"/><path d="M30 0V141A237.5 237.5 0 0 0 470 141V0"/><rect x="170" width="160" height="190"/><path d="M190 190A60 60 0 0 0 310 190M190 470A60 60 0 0 1 310 470M220 40H280"/><circle cx="250" cy="52" r="8"/></g><g fill="#fff" stroke="#08291e" stroke-width="4"><circle cx="206" cy="110" r="15"/><circle cx="148" cy="203" r="15"/><circle cx="396" cy="285" r="15"/><circle cx="250" cy="420" r="15"/></g></svg>`;

export function GET() {
  return new ImageResponse(
    (
      <div style={{ display: "flex", width: "100%", height: "100%", padding: "60px 70px", alignItems: "center", justifyContent: "space-between", background: "#0e4a37", color: "#fff", fontFamily: "sans-serif" }}>
        <div style={{ display: "flex", flexDirection: "column", width: 480 }}>
          <div style={{ display: "flex", fontSize: 136, fontWeight: 800, lineHeight: 0.95, letterSpacing: -4 }}>{GAME_NAME}</div>
          <div style={{ display: "flex", marginTop: 32, fontSize: 36, lineHeight: 1.35 }}>Seven questions on tonight&apos;s NBA games. The rarer the pick, the longer the shot.</div>
        </div>
        {/* eslint-disable-next-line @next/next/no-img-element -- drawn by next/og, not a page */}
        <img src={`data:image/svg+xml;base64,${Buffer.from(COURT).toString("base64")}`} width={540} height={508} alt="" />
      </div>
    ),
    { width: 1200, height: 630, headers: { "Cache-Control": "public, max-age=86400" } },
  );
}
