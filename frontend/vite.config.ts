import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies /api to the docker gateway (run `docker compose up` first).
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://localhost:3000" } },
});
