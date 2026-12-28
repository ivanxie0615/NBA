import { notFound } from "next/navigation";

import { JerseyPreview } from "./jersey-preview";

/** Dev-only, temporary: the shipped jersey vs prototype upgrades (key d toggles). */
export default function JerseyPreviewPage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <JerseyPreview />;
}
