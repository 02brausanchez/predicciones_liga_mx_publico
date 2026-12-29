import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      // El registro se hace en main.tsx para recargar en cuanto el nuevo
      // Service Worker toma el control (evita servir un bundle precacheado viejo).
      injectRegister: false,
      // `favicon.svg` no existe en `public/`: solo se incluye el script del SW.
      includeAssets: ["push-notifications.js"],
      manifest: {
        name: "Predicciones Liguilla Liga MX",
        short_name: "Predicciones",
        description: "Operación de predicciones para la Liguilla de Liga MX.",
        theme_color: "#F4F6F9",
        background_color: "#F4F6F9",
        display: "standalone",
        start_url: "/",
      },
      workbox: {
        importScripts: ["/push-notifications.js"],
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [/^\/api\//],
        cleanupOutdatedCaches: true,
        clientsClaim: true,
        skipWaiting: true,
        globPatterns: ["**/*.{js,css,html,svg,png,ttf,woff2}"],
        // Escudos, logos, banners e íconos no se descargan en la instalación del
        // SW (REF-01): se guardan en caché la primera vez que se muestran.
        globIgnores: ["logos/**"],
        maximumFileSizeToCacheInBytes: 1024 * 1024,
        runtimeCaching: [
          {
            urlPattern: /\/logos\/.+\.png$/,
            handler: "CacheFirst",
            options: {
              cacheName: "logos",
              expiration: { maxEntries: 80, maxAgeSeconds: 7 * 24 * 60 * 60 },
              cacheableResponse: { statuses: [200] },
            },
          },
        ],
      },
      devOptions: { enabled: false },
    }),
  ],
  test: {
    environment: "jsdom",
    clearMocks: true,
  },
});
