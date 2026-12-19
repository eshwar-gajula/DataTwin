import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    strictPort: true,
    proxy: {
      "/api": `http://127.0.0.1:${process.env.DATATWIN_API_PORT ?? "8010"}`,
      "/docs": `http://127.0.0.1:${process.env.DATATWIN_API_PORT ?? "8010"}`,
      "/openapi.json": `http://127.0.0.1:${process.env.DATATWIN_API_PORT ?? "8010"}`,
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    css: true,
    restoreMocks: true,
    include: ["src/**/*.{test,spec}.{js,ts,jsx,tsx}"],
  },
});

