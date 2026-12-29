import { useCallback, useEffect, useState } from "react";
import { getOfflineStatus } from "../services/offlineStorage";

export function useOnlineStatus(enabled = true) {
  const [online, setOnline] = useState(navigator.onLine);
  const [pendingCount, setPendingCount] = useState(0);
  const [lastSync, setLastSync] = useState<string | null>(null);
  const [storageError, setStorageError] = useState<string | null>(null);

  const refreshOfflineStatus = useCallback(async () => {
    try {
      const state = await getOfflineStatus();
      setPendingCount(state.pendingCount);
      setLastSync(state.lastSync);
      setStorageError(null);
    } catch (error) {
      setStorageError(
        error instanceof Error
          ? error.message
          : "No se pudo consultar el almacenamiento local.",
      );
    }
  }, []);

  useEffect(() => {
    const handleOnline = () => setOnline(true);
    const handleOffline = () => setOnline(false);
    const handleStorageChange = () => {
      if (enabled) {
        void refreshOfflineStatus();
      }
    };
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    window.addEventListener("offline-storage-change", handleStorageChange);
    if (enabled) {
      void refreshOfflineStatus();
    }
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("offline-storage-change", handleStorageChange);
    };
  }, [enabled, refreshOfflineStatus]);

  return {
    online,
    pendingCount,
    lastSync,
    storageError,
    refreshOfflineStatus,
  };
}
