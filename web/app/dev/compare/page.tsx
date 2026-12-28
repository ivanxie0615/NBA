import { notFound } from "next/navigation";

import { CompareLab } from "./compare-lab";

/** Dev-only, temporary: Meshy's raw model next to the shipped player.glb, plain shading. */
export default function ComparePage() {
  if (process.env.NODE_ENV === "production") notFound();
  return <CompareLab />;
}
