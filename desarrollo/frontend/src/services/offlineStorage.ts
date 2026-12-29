import { openDB, type DBSchema, type IDBPDatabase } from "idb";
import type {
  PendingRedemption,
  RewardCodeStatus,
  StaffRewardCode,
  StaffWinner,
} from "../api/types";

interface CachedRewardCode extends StaffRewardCode {
  negocio_slug: string;
  participante_id: string;
}

interface OfflineMetadata {
  key: "active-business" | "last-sync" | "active-tournament";
  value: string;
}

/** Liguilla y ronda activas con las que se llenó la caché local. */
export interface TournamentScope {
  torneo_id: string | null;
  fase_activa_id: string | null;
}

interface OfflineDatabase extends DBSchema {
  codes: {
    key: [string, string];
    value: CachedRewardCode;
    indexes: { "by-business": string };
  };
  events: {
    key: string;
    value: PendingRedemption;
  };
  metadata: {
    key: OfflineMetadata["key"];
    value: OfflineMetadata;
  };
}

const DATABASE_NAME = "predicciones-offline";
const DATABASE_VERSION = 1;
let databasePromise: Promise<IDBPDatabase<OfflineDatabase>> | undefined;

function openDatabase() {
  databasePromise ??= openDB<OfflineDatabase>(
    DATABASE_NAME,
    DATABASE_VERSION,
    {
      upgrade(database) {
        const codes = database.createObjectStore("codes", {
          keyPath: ["negocio_slug", "codigo"],
        });
        codes.createIndex("by-business", "negocio_slug");
        database.createObjectStore("events", { keyPath: "evento_canje_id" });
        database.createObjectStore("metadata", { keyPath: "key" });
      },
    },
  );
  return databasePromise;
}

/**
 * Activa la caché local de un negocio. Al cambiar de negocio se vacían los
 * códigos esperados del anterior, pero la cola de canjes offline (`events`)
 * NUNCA se borra: son premios ya entregados que deben llegar al servidor para
 * evitar un doble canje (SEC-04). La sincronización filtra por `negocio_slug`.
 */
export async function activateBusinessScope(negocioSlug: string): Promise<void> {
  const database = await openDatabase();
  const transaction = database.transaction(["codes", "metadata"], "readwrite");
  const metadata = transaction.objectStore("metadata");
  const activeBusiness = await metadata.get("active-business");
  if (!activeBusiness || activeBusiness.value !== negocioSlug) {
    await Promise.all([
      transaction.objectStore("codes").clear(),
      metadata.clear(),
    ]);
  }
  await metadata.put({ key: "active-business", value: negocioSlug });
  await transaction.done;
  notifyStorageChange();
}

export async function getTournamentScope(): Promise<TournamentScope | null> {
  const database = await openDatabase();
  const stored = await database.get("metadata", "active-tournament");
  if (!stored) return null;
  try {
    return JSON.parse(stored.value) as TournamentScope;
  } catch {
    return null;
  }
}

/**
 * Registra la Liguilla activa del servidor. Si cambió (nueva Liguilla,
 * otra activada o la anterior borrada), vacía los códigos guardados para que
 * los ganadores pasados no sigan en pantalla ni sirvan offline. La cola de
 * canjes pendientes se conserva: son entregas reales que deben sincronizarse.
 * Devuelve `true` cuando la Liguilla cambió.
 */
export async function syncTournamentScope(scope: TournamentScope): Promise<boolean> {
  const database = await openDatabase();
  const transaction = database.transaction(["codes", "metadata"], "readwrite");
  const metadata = transaction.objectStore("metadata");
  const stored = await metadata.get("active-tournament");
  let previous: TournamentScope | null = null;
  try {
    previous = stored ? (JSON.parse(stored.value) as TournamentScope) : null;
  } catch {
    previous = null;
  }
  const changed = previous !== null && previous.torneo_id !== scope.torneo_id;
  if (changed || scope.torneo_id === null) {
    await transaction.objectStore("codes").clear();
  }
  await metadata.put({ key: "active-tournament", value: JSON.stringify(scope) });
  await transaction.done;
  if (changed) notifyStorageChange();
  return changed;
}

export async function replaceCachedCodes(
  negocioSlug: string,
  winners: StaffWinner[],
): Promise<void> {
  await activateBusinessScope(negocioSlug);
  const database = await openDatabase();
  const pendingEvents = await database.getAll("events");
  const pendingCodes = new Map(
    pendingEvents
      .filter((event) => event.negocio_slug === negocioSlug)
      .map((event) => [event.codigo, event.fecha_local]),
  );
  const transaction = database.transaction("codes", "readwrite");
  const store = transaction.objectStore("codes");
  await store.clear();
  for (const winner of winners) {
    for (const code of winner.codigos) {
      if (isReleasedStatus(code.estado)) {
        const pendingDate = pendingCodes.get(code.codigo);
        await store.put({
          ...code,
          ...(pendingDate
            ? { estado: "RECLAMADO" as const, fecha_reclamo: pendingDate }
            : {}),
          negocio_slug: negocioSlug,
          participante_id: winner.participante_id,
        });
      }
    }
  }
  await transaction.done;
}

export async function getCachedCodes(
  negocioSlug: string,
): Promise<CachedRewardCode[]> {
  const database = await openDatabase();
  return database.getAllFromIndex("codes", "by-business", negocioSlug);
}

export async function findCachedCode(
  negocioSlug: string,
  codigo: string,
): Promise<StaffRewardCode | undefined> {
  const database = await openDatabase();
  return database.get("codes", [negocioSlug, codigo]);
}

export async function updateCachedCode(
  negocioSlug: string,
  codigo: string,
  update: Partial<StaffRewardCode>,
): Promise<void> {
  const database = await openDatabase();
  const transaction = database.transaction("codes", "readwrite");
  const store = transaction.objectStore("codes");
  const key: [string, string] = [negocioSlug, codigo];
  const existing = await store.get(key);
  if (existing) {
    await store.put({ ...existing, ...update });
  }
  await transaction.done;
}

export async function addPendingRedemption(
  event: PendingRedemption,
): Promise<void> {
  const database = await openDatabase();
  const activeBusiness = await database.get("metadata", "active-business");
  if (!activeBusiness || activeBusiness.value !== event.negocio_slug) {
    throw new Error("El evento no pertenece al establecimiento activo.");
  }
  await database.put("events", event);
  notifyStorageChange();
}

export async function getPendingRedemptions(): Promise<PendingRedemption[]> {
  const database = await openDatabase();
  return database.getAll("events");
}

export async function removePendingRedemption(
  eventoCanjeId: string,
): Promise<void> {
  const database = await openDatabase();
  await database.delete("events", eventoCanjeId);
  notifyStorageChange();
}

export async function saveLastSync(at: Date = new Date()): Promise<void> {
  const database = await openDatabase();
  await database.put("metadata", {
    key: "last-sync",
    value: at.toISOString(),
  });
  notifyStorageChange();
}

/** Canjes offline sin sincronizar; con `negocioSlug`, solo los de ese negocio. */
export async function countPendingRedemptions(negocioSlug?: string): Promise<number> {
  const events = await getPendingRedemptions();
  return negocioSlug
    ? events.filter((event) => event.negocio_slug === negocioSlug).length
    : events.length;
}

export async function getOfflineStatus(): Promise<{
  pendingCount: number;
  lastSync: string | null;
}> {
  const database = await openDatabase();
  const [activeBusiness, lastSync] = await Promise.all([
    database.get("metadata", "active-business"),
    database.get("metadata", "last-sync"),
  ]);
  // El indicador muestra los pendientes del negocio activo; los de otro negocio
  // se conservan hasta que su encargado vuelva a sincronizar en este equipo.
  const pendingCount = await countPendingRedemptions(activeBusiness?.value);
  return { pendingCount, lastSync: lastSync?.value ?? null };
}

/**
 * Vacía la caché local (códigos esperados y metadatos). Por seguridad la cola
 * de canjes offline se conserva salvo que se pida explícitamente descartarla
 * (`includePendingRedemptions`), algo que la interfaz nunca hace (SEC-04).
 */
export async function clearOfflineStorage(
  { includePendingRedemptions = false }: { includePendingRedemptions?: boolean } = {},
): Promise<void> {
  const database = await openDatabase();
  const transaction = database.transaction(
    ["codes", "events", "metadata"],
    "readwrite",
  );
  await Promise.all([
    transaction.objectStore("codes").clear(),
    includePendingRedemptions
      ? transaction.objectStore("events").clear()
      : Promise.resolve(),
    transaction.objectStore("metadata").clear(),
  ]);
  await transaction.done;
  notifyStorageChange();
}

function isReleasedStatus(status: RewardCodeStatus): boolean {
  return status === "VALIDO" || status === "RECLAMADO" || status === "VENCIDO";
}

function notifyStorageChange() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("offline-storage-change"));
  }
}
