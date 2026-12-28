import { describe, expect, it } from "vitest";

import { getTeam, requireTeam, teamFullName, teams } from "@/lib/teams";

describe("teams", () => {
  it("has 30 teams with unique ids and abbreviations", () => {
    expect(teams).toHaveLength(30);
    expect(new Set(teams.map((t) => t.team_id)).size).toBe(30);
    expect(new Set(teams.map((t) => t.abbr)).size).toBe(30);
  });

  it("uses valid hex colors for team and jersey colors", () => {
    const hex = /^#[0-9A-Fa-f]{6}$/;
    for (const t of teams) {
      expect(t.colors.primary).toMatch(hex);
      expect(t.colors.secondary).toMatch(hex);
      for (const way of [t.jersey.primary, t.jersey.alt]) {
        for (const c of [way.base, way.trim, way.text, way.shorts]) expect(c).toMatch(hex);
        // The trim details are optional; the shader draws at most three collar layers.
        const collar = way.collar ?? [];
        expect(collar.length).toBeLessThanOrEqual(3);
        for (const c of collar) expect(c).toMatch(hex);
        if (way.outline) expect(way.outline).toMatch(hex);
        if (way.side) {
          expect(way.side.color).toMatch(hex);
          expect(["both", "shorts"]).toContain(way.side.on);
        }
      }
    }
  });

  it("looks teams up by abbreviation and id", () => {
    const bos = requireTeam("bos");
    expect(teamFullName(bos)).toBe("Boston Celtics");
    expect(getTeam(bos.team_id)).toBe(bos);
    expect(getTeam("XXX")).toBeUndefined();
    expect(() => requireTeam("XXX")).toThrow();
  });
});
