import "fake-indexeddb/auto";
import { afterEach, describe, expect, it } from "vitest";
import type { PendingRedemption, StaffWinner } from "../api/types";
import {
  activateBusinessScope,
  addPendingRedemption,
  clearOfflineStorage,
  countPendingRedemptions,
  getCachedCodes,
  getOfflineStatus,
  getPendingRedemptions,
  replaceCachedCodes,
} from "./offlineStorage";

const reward: StaffWinner[] = [
  {
    participante_id: "participant-1",
    codigos: [
      {
        codigo: "ABC23",
        estado: "VALIDO",
        descripcion_premio: "2 paletas",
        compra_minima: "50.00",
        fecha_vencimiento: "2026-12-06T18:30:00-06:00",
        fecha_reclamo: null,
      },
    ],
  },
];

const pendingEvent: PendingRedemption = {
  evento_canje_id: "event-1",
  codigo: "ABC23",
  fecha_local: "2026-11-29T17:15:00-06:00",
  negocio_slug: "los-peques",
};

afterEach(async () => {
  await clearOfflineStorage({ includePendingRedemptions: true });
});

describe("offlineStorage", () => {
  it("keeps pending redemptions of the previous business when switching (SEC-04)", async () => {
    await activateBusinessScope("los-peques");
    await replaceCachedCodes("los-peques", reward);
    await addPendingRedemption(pendingEvent);

    expect(await getPendingRedemptions()).toEqual([pendingEvent]);
    expect(await getCachedCodes("los-peques")).toHaveLength(1);

    await activateBusinessScope("el-nuevo-milenio");
    // Los códigos esperados del otro negocio se descartan, la cola no.
    expect(await getCachedCodes("el-nuevo-milenio")).toEqual([]);
    expect(await getCachedCodes("los-peques")).toEqual([]);
    expect(await getPendingRedemptions()).toEqual([pendingEvent]);
    // El indicador del negocio activo no mezcla pendientes ajenos.
    expect((await getOfflineStatus()).pendingCount).toBe(0);
    expect(await countPendingRedemptions("los-peques")).toBe(1);

    await activateBusinessScope("los-peques");
    expect((await getOfflineStatus()).pendingCount).toBe(1);
  });

  it("keeps a locally redeemed code reserved when refreshing the server cache", async () => {
    await activateBusinessScope("los-peques");
    await replaceCachedCodes("los-peques", reward);
    await addPendingRedemption(pendingEvent);

    await replaceCachedCodes("los-peques", reward);

    const [cached] = await getCachedCodes("los-peques");
    expect(cached.estado).toBe("RECLAMADO");
    expect(cached.fecha_reclamo).toBe(pendingEvent.fecha_local);
  });

  it("clears cached codes on sign out but never drops the offline queue (SEC-04)", async () => {
    await activateBusinessScope("los-peques");
    await replaceCachedCodes("los-peques", reward);
    await addPendingRedemption(pendingEvent);

    await clearOfflineStorage();

    expect(await getCachedCodes("los-peques")).toEqual([]);
    expect(await getPendingRedemptions()).toEqual([pendingEvent]);

    await clearOfflineStorage({ includePendingRedemptions: true });
    expect(await getPendingRedemptions()).toEqual([]);
  });
});
