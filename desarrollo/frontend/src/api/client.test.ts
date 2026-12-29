import { afterEach, describe, expect, it, vi } from "vitest";
import {
  api,
  ApiError,
  STAFF_SESSION_EXPIRED_EVENT,
} from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("authenticated API requests", () => {
  it("announces an expired staff session after a 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Token inválido o expirado." }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    const expired = vi.fn();
    window.addEventListener(STAFF_SESSION_EXPIRED_EVENT, expired);

    await expect(api.getAdminMatches("expired-token")).rejects.toMatchObject({
      message: "Token inválido o expirado.",
      status: 401,
    } satisfies Partial<ApiError>);

    expect(expired).toHaveBeenCalledOnce();
    window.removeEventListener(STAFF_SESSION_EXPIRED_EVENT, expired);
  });

  it("includes the selected tournament and round in list and action paths", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response("[]", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        partido_id: "match-1",
        codigos_liberados: 0,
        estado: "CERRADO_ENVIADO",
      }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }));
    vi.stubGlobal("fetch", fetchMock);

    await api.getAdminMatches("admin-token", "tournament-id", "SEMIFINAL");
    await api.sendRewardCodes("admin-token", "match-1", "tournament-id", "SEMIFINAL");

    expect(fetchMock.mock.calls[0][0]).toBe(
      "/api/v1/admin/partidos?torneo_id=tournament-id&tipo_fase=SEMIFINAL",
    );
    expect(fetchMock.mock.calls[1][0]).toBe(
      "/api/v1/admin/partidos/match-1/enviar-codigos?torneo_id=tournament-id&tipo_fase=SEMIFINAL",
    );
  });
});
