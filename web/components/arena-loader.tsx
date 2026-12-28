import { BallMark } from "@/components/ball-mark";

import "./arena-loader.css";

/**
 * The loading screen: the site's basketball dribbling, a mono label and
 * a red hairline sweeping under it. It fades in after a beat, so quick loads never flash it.
 */
export function ArenaLoader({ label }: { label: string }) {
  return (
    <div className="arena-loader" role="status">
      <div className="arena-loader__court" aria-hidden>
        <span className="arena-loader__ball">
          <BallMark className="arena-loader__mark" />
        </span>
        <span className="arena-loader__shadow" />
      </div>
      <p className="arena-loader__label">{label}</p>
      <span className="arena-loader__line" aria-hidden />
    </div>
  );
}
