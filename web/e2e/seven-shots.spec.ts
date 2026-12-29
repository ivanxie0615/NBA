import { expect, type Page, test } from "@playwright/test";

import { shortDate } from "@/lib/dates";
import { STORAGE_KEY } from "@/lib/daily/storage";

import { clearDay, finish, player, pool, ruleOut, seed, today } from "./seed";

let available = true;
test.beforeAll(async () => {
  // Like the other database tests: skipped on a machine without the test Postgres, never in CI.
  available = await pool.query("select 1").then(() => true, () => false);
  test.skip(!available && !process.env.CI, "no test Postgres (docker compose up -d db)");
  await seed();
});
test.afterAll(async () => {
  if (available) await pool.query("drop schema if exists e2e cascade");
  await pool.end();
});

/** Every pick of the main test, in order, and the tier it must reveal. */
const PICKS: [name: string, tier: string][] = [
  ["Knicks", "Uncommon"],
  ["Lakers", "Common"],
  [player(2, 9), "Legendary"],
  [player(3, 2), "Rare"],
  [player(4, 1), "Uncommon"],
  [player(5, 0), "Common"],
  [player(6, 2), "Rare"],
];

const option = (page: Page, name: string) => page.getByRole("radio", { name: new RegExp(name) });
const shoot = (page: Page) => page.getByRole("button", { name: "Take the shot" }).click();

async function answer(page: Page, name: string, tier: string) {
  await option(page, name).check();
  await shoot(page);
  await expect(page.getByRole("heading", { name: tier, exact: true })).toBeVisible();
}

/** The server reuses the day's set for a moment (DAILY_CACHE_MOST_SECONDS), so changes take one to show. */
const served = (page: Page, seen: (body: string) => boolean) =>
  expect.poll(async () => seen(await (await page.request.get("/api/daily")).text()), { timeout: 45_000, intervals: [1000] }).toBe(true);

/** The analytics events the page sent. Vercel's script isn't there to collect them, so they queue. */
const tracked = (page: Page) =>
  page.evaluate(() =>
    (window.vaq ?? []).filter(([type]) => type === "event").map(([, e]) => {
      const { name, data } = e as { name: string; data?: object };
      return [name, data ?? {}];
    }),
  );

test("plays all seven, reloads, and comes back to the settled score", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const sent: string[] = [];
  page.on("response", async (r) => {
    if (new URL(r.url()).pathname === "/api/daily") sent.push(await r.text().catch(() => ""));
  });

  await page.goto("/");
  // Already tomorrow in Tokyo for much of the day, and still "tonight" for these games.
  await expect(page.locator("#main").getByText("Seven questions on tonight's NBA games.")).toBeVisible();
  await page.getByRole("button", { name: "Play", exact: true }).click();
  for (const [i, [name, tier]] of PICKS.entries()) {
    await expect(page.getByText(`${i + 1} of 7`)).toBeVisible();
    await expect(page.getByText(/Common|Uncommon|Rare|Legendary/)).toHaveCount(0);
    if (i === 2) {
      await page.getByRole("searchbox").fill(name.split(" ")[0].toLowerCase());
      await expect(page.getByRole("radio")).toHaveCount(1);
    }
    await answer(page, name, tier);
    if (i < 6) await page.getByRole("button", { name: "Next question" }).click();
  }
  await page.getByRole("button", { name: "See your shot chart" }).click();
  await expect(page.getByRole("heading", { name: "7 shots up" })).toBeVisible();
  await expect(page.getByText("Worth up to 400 points.")).toBeVisible();
  expect(await tracked(page)).toEqual([
    ["Game started", {}],
    ...PICKS.map(([, tier], i) => ["Question answered", { question: i + 1, tier }]),
    ["Game finished", { answered: 7 }],
  ]);
  expect(sent.length).toBeGreaterThan(0);
  expect(sent.join()).not.toMatch(/"(tier|full|chance|points|place)"/);

  await page.reload();
  await expect(page.getByRole("heading", { name: "7 shots up" })).toBeVisible();
  for (const [name] of PICKS) await expect(page.getByRole("listitem").filter({ hasText: name })).toBeVisible();

  // A win, a loss, a tie for 2nd, 4th, a player who sat out, a tie for 1st, and 2nd lowest.
  await finish({
    Knicks: [1, 1, 50],
    Celtics: [null, 0, 0],
    [player(2, 0)]: [1, 31, 25],
    [player(2, 9)]: [2, 27, 50],
    [player(2, 1)]: [2, 27, 25],
    [player(3, 2)]: [4, 9, 19],
    [player(4, 1)]: null,
    [player(5, 0)]: [1, 3, 25],
    [player(5, 1)]: [1, 3, 50],
    [player(6, 2)]: [2, 11, 38],
  });
  await served(page, (body) => body.includes('"settled":true'));
  await page.reload();
  await expect(page.getByRole("heading", { name: "182 points" })).toBeVisible();
  await expect(page.getByText("Of a possible 350 with these picks. 1 void pick doesn't count.")).toBeVisible();
  const row = (name: string) => page.getByRole("listitem").filter({ hasText: name });
  await expect(row("Knicks")).toContainText("Full score. Won");
  await expect(row("Lakers")).toContainText("Miss. Lost");
  await expect(row(`3. Who scores`)).toContainText(`Partial score. 2nd with 27 points. ${player(2, 0)} finished first`);
  await expect(row(player(3, 2))).toContainText("4th with 9 rebounds");
  await expect(row(player(4, 1))).toContainText("Void: he didn't play. It doesn't count.");
  await expect(row("6. Who blocks")).toContainText("Full score. 1st with 3 blocks");
  await expect(row(player(6, 2))).toContainText("2nd with 11 points");

  await page.getByRole("button", { name: "Share result" }).click();
  await expect(page.getByText("Copied. No player names in it.")).toBeVisible();
  const text = await page.evaluate(() => navigator.clipboard.readText());
  expect(text.split("\n").slice(0, 7)).toEqual([
    `Seven Shots, ${shortDate(today())}`, "182 points of 350", "",
    "Rim ✕ ●", "Mid-range ● –", "Three ◐ ◐", "Half court ◐",
  ]);
  expect(await tracked(page)).toEqual([["Result shared", { how: "copy" }]]);
  expect(errors).toEqual([]);
});

test.describe("a fresh evening", () => {
  test.beforeAll(async ({ browser }) => {
    await seed();
    const page = await browser.newPage();
    await served(page, (body) => body.includes('"settled":false'));
    await page.close();
  });

  test("a player ruled out before the lock can be replaced; a started game can't be picked", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await answer(page, "Celtics", "Common");
    await page.getByRole("button", { name: "Next question" }).click();
    await answer(page, "Nuggets", "Uncommon");
    await page.getByRole("button", { name: "Next question" }).click();
    await answer(page, player(2, 1), "Uncommon");
    await page.getByRole("button", { name: "Next question" }).click();
    await answer(page, player(3, 1), "Uncommon");
    await page.getByRole("button", { name: "Next question" }).click();
    await answer(page, player(4, 1), "Uncommon");
    await page.getByRole("button", { name: "Next question" }).click();
    await answer(page, player(5, 1), "Uncommon");
    await page.getByRole("button", { name: "Next question" }).click();
    await expect(page.getByText("7 of 7")).toBeVisible();

    await ruleOut(player(2, 1));
    // The page is open on question 7 while its first game tips off.
    await pool.query("update daily_questions set game_ids = '{e1}' where q = 6");
    await pool.query("update daily_options set game_id = 'e1' where q = 6");
    await pool.query("update daily_questions set game_ids = '{e2}' where q = 2");
    await pool.query("update daily_options set game_id = 'e2' where q = 2");
    await pool.query("update games set tipoff_utc = now(), status = 'live' where game_id = 'e1'");
    await served(page, (body) => body.includes('"state":"locked"') && body.includes('"out":true'));
    await option(page, player(6, 0)).check();
    await shoot(page);
    await expect(page.getByText("7. Who scores the fewest points?")).toBeVisible();
    await expect(page.getByText("Locked before you picked")).toBeVisible();

    await page.reload();
    await expect(page.getByText(`${player(2, 1)} was ruled out before the game, so question 3 is open again.`)).toBeVisible();
    await page.getByRole("button", { name: "Pick again" }).click();
    await expect(option(page, player(2, 1))).toBeDisabled();
    await answer(page, player(2, 3), "Legendary");
    // A re-pick isn't a new answer.
    expect((await tracked(page)).filter(([name]) => name === "Question answered")).toEqual([]);
    await page.getByRole("button", { name: "See your shot chart" }).click();
    await expect(page.getByRole("listitem").filter({ hasText: player(2, 3) })).toBeVisible();
  });

  test("blocked storage still plays, and says the picks won't last", async ({ page }) => {
    await page.addInitScript(() => {
      Object.defineProperty(window, "localStorage", { get() { throw new DOMException("blocked", "SecurityError"); } });
    });
    await page.goto("/");
    await expect(page.getByText("This browser is blocking storage")).toBeVisible();
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await answer(page, "Nuggets", "Uncommon");
    await page.reload();
    await expect(page.getByRole("button", { name: "Play", exact: true })).toBeEnabled();
  });

  test("damaged and cleared storage start over instead of breaking", async ({ page }) => {
    await page.addInitScript((key) => {
      if (!sessionStorage.getItem("once")) localStorage.setItem(key, "{not json");
      sessionStorage.setItem("once", "1");
    }, STORAGE_KEY);
    await page.goto("/");
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await answer(page, "Nuggets", "Uncommon");
    await page.reload();
    await expect(page.getByRole("button", { name: "Keep playing" })).toBeVisible();
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    await expect(page.getByRole("button", { name: "Play", exact: true })).toBeEnabled();
  });
});

test("says when questions aren't out yet, and when nothing is scheduled", async ({ page }) => {
  await clearDay(true);
  await served(page, (body) => body.includes('"soon"'));
  await page.goto("/");
  await expect(page.getByText(/questions come out in the morning, around 9:15 AM Eastern/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Play", exact: true })).toHaveCount(0);

  await clearDay(false);
  await served(page, (body) => body.includes('"none"'));
  await page.goto("/");
  await expect(page.getByText("No games are scheduled right now.")).toBeVisible();
});
