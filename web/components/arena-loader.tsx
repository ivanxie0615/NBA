import { BallMark } from "@/components/ball-mark";

import "./arena-loader.css";

/** Loading: the site's ball turning slowly in place over one quiet line of text. */
export function ArenaLoader() {
  return (
    <div className="arena-loader" role="status">
      <BallMark className="arena-loader__ball" />
      <p className="arena-loader__label">Loading, just one moment</p>
    </div>
  );
}
