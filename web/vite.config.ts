import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { readdirSync, readFileSync } from "node:fs";

const folder = new URL("../data/policies/", import.meta.url);
const policies = Object.fromEntries(
  readdirSync(folder)
    .filter((name) => name.endsWith(".md"))
    .map((name) => [name, readFileSync(new URL(name, folder), "utf8")]),
);

export default defineConfig({
  plugins: [react()],
  // Only published store policies and the three fictional sample PDFs belong in the client.
  define: { __POLICIES__: JSON.stringify(policies) },
  publicDir: "../ui/samples",
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "^/api/": {
        target: process.env.SHOPMATE_API || "http://127.0.0.1:8000",
        rewrite: (path) => path.slice(4),
        configure(proxy) {
          proxy.on("proxyReq", (req) => {
            req.removeHeader("x-visitor-ip");
            req.removeHeader("x-forwarded-for");
          });
        },
      },
    },
  },
});
