import { defineConfig } from "@playwright/test";
const baseURL = "http://127.0.0.1:5176";
export default defineConfig({
  testDir: "./tests",
  use: {
    baseURL,
    launchOptions: { executablePath: process.env.BROWSER_PATH },
    reducedMotion: "reduce",
  },
  webServer: { command: "npm run dev -- --port 5176", url: baseURL },
  projects: [
    { name: "desktop", use: { viewport: { width: 1340, height: 860 } } },
    { name: "mobile", use: { viewport: { width: 360, height: 780 } } },
  ],
});
