import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** The part of the proxy used here. Its full type needs the Node.js type package. */
interface ErrorSource {
  on(
    event: "error",
    listener: (
      error: unknown,
      request: unknown,
      response: { headersSent?: boolean; writeHead?: (status: number) => { end: () => void } },
    ) => void,
  ): void;
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true, // the backend only accepts logins from this address
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        configure: (proxy) => {
          // Answer like a hosting provider does while the backend is asleep.
          (proxy as unknown as ErrorSource).on("error", (_error, _request, response) => {
            if (!response.headersSent) response.writeHead?.(503).end();
          });
        },
      },
    },
  },
  test: { environment: "jsdom" },
});
