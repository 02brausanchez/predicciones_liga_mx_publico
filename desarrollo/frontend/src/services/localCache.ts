import { clearOfflineStorage } from "./offlineStorage";

/**
 * Vacía la caché local del navegador usada por el panel: IndexedDB (lista
 * esperada de códigos; la cola de canjes offline pendientes se conserva para
 * no perder entregas reales, SEC-04) y la Cache Storage del
 * Service Worker. La caché de TanStack Query se reinicia aparte con
 * `queryClient.resetQueries()`. Workbox vuelve a descargar desde la red lo
 * que necesite, así que la aplicación sigue funcionando en línea.
 */
export async function clearBrowserCaches(): Promise<{ swCaches: number }> {
  await clearOfflineStorage();
  let swCaches = 0;
  if (typeof caches !== "undefined") {
    const keys = await caches.keys();
    await Promise.all(keys.map((key) => caches.delete(key)));
    swCaches = keys.length;
  }
  if (typeof navigator !== "undefined" && navigator.serviceWorker?.getRegistration) {
    const registration = await navigator.serviceWorker.getRegistration().catch(() => undefined);
    await registration?.update().catch(() => undefined);
  }
  return { swCaches };
}
