import { defineConfig } from "@playwright/test";

import { E2E_DATABASE_URL } from "./e2e/seed";

/**
 * Plays the daily game in a real browser: `pnpm build && pnpm test:e2e`. Needs Google Chrome and
 * the test Postgres (`docker compose up -d db`). The site runs on its own port against a schema of
 * its own in the test database, so it never touches the dev or prod data.
 */
const PORT = 3111;

export default defineConfig({
  testDir: "e2e",
  // One schema, changed as the evening goes on: the tests run in order.
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  forbidOnly: !!process.env.CI,
  reporter: "list",
  use: {
    baseURL: `http://localhost:${PORT}`,
    channel: "chrome",
    viewport: { width: 390, height: 844 },
    // Half a day ahead of the games: the page must go by Eastern time, not the visitor's.
    timezoneId: "Asia/Tokyo",
    reducedMotion: "reduce",
    permissions: ["clipboard-read", "clipboard-write"],
    trace: "retain-on-failure",
  },
  webServer: {
    command: `pnpm exec next start -p ${PORT}`,
    // Static, so it's up before the database is ready.
    url: `http://localhost:${PORT}/robots.txt`,
    env: { DATABASE_URL: E2E_DATABASE_URL, NEXT_TELEMETRY_DISABLED: "1", DAILY_CACHE_MOST_SECONDS: "2" },
  },
});
