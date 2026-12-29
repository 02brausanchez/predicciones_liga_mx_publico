"""Limitador de intentos de login del personal (SEC-03).

Diseño:
- Vive **en memoria del proceso** y no se persiste en la base de datos: la IP
  solo se usa como clave temporal y nunca se guarda ni se registra (RN-03).
- Es **por proceso**: el backend corre con un único worker de Uvicorn. Si algún
  día se usan varios workers o réplicas, cada uno tendrá su propio contador y
  habría que moverlo a un almacén compartido.
- Dos claves independientes:
  * ``(IP, cuenta)``: tras ``pair_free_failures`` fallos seguidos, bloqueo con
    backoff exponencial (60 s, 120 s, 240 s… hasta 15 min). Frena la fuerza
    bruta del PIN de 4 dígitos sin bloquear la cuenta para otros dispositivos,
    así que un atacante no puede dejar fuera al encargado real (DoS).
  * ``IP``: demasiados fallos desde un mismo origen contra cualquier cuenta en
    una ventana deslizante bloquean ese origen.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class LoginBlock:
    scope: Literal["CUENTA", "ORIGEN"]
    retry_after: int


@dataclass
class _PairState:
    failures: int = 0
    locked_until: float = 0.0
    last_seen: float = 0.0


@dataclass
class _OriginState:
    failures: deque[float] = field(default_factory=deque)
    locked_until: float = 0.0
    last_seen: float = 0.0


class LoginRateLimiter:
    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        pair_free_failures: int = 5,
        pair_base_lock_seconds: float = 60.0,
        pair_max_lock_seconds: float = 15 * 60.0,
        origin_max_failures: int = 20,
        origin_window_seconds: float = 15 * 60.0,
        origin_lock_seconds: float = 15 * 60.0,
        idle_ttl_seconds: float = 60 * 60.0,
        max_entries: int = 10_000,
    ) -> None:
        self._clock = clock
        self.pair_free_failures = pair_free_failures
        self.pair_base_lock_seconds = pair_base_lock_seconds
        self.pair_max_lock_seconds = pair_max_lock_seconds
        self.origin_max_failures = origin_max_failures
        self.origin_window_seconds = origin_window_seconds
        self.origin_lock_seconds = origin_lock_seconds
        self.idle_ttl_seconds = idle_ttl_seconds
        self.max_entries = max_entries
        self._pairs: dict[tuple[str, str], _PairState] = {}
        self._origins: dict[str, _OriginState] = {}
        self._lock = threading.Lock()

    def check(self, origin: str, account: str) -> LoginBlock | None:
        """Devuelve el bloqueo vigente para el intento, o ``None`` si puede seguir."""
        now = self._clock()
        with self._lock:
            origin_state = self._origins.get(origin)
            if origin_state and origin_state.locked_until > now:
                return LoginBlock("ORIGEN", self._seconds(origin_state.locked_until - now))
            pair_state = self._pairs.get((origin, account))
            if pair_state and pair_state.locked_until > now:
                return LoginBlock("CUENTA", self._seconds(pair_state.locked_until - now))
        return None

    def register_failure(self, origin: str, account: str) -> LoginBlock | None:
        """Cuenta un fallo; devuelve el bloqueo que este fallo activa, si alguno."""
        now = self._clock()
        with self._lock:
            self._prune(now)
            block: LoginBlock | None = None

            pair_state = self._pairs.setdefault((origin, account), _PairState())
            pair_state.failures += 1
            pair_state.last_seen = now
            if pair_state.failures >= self.pair_free_failures:
                exponent = pair_state.failures - self.pair_free_failures
                lock_seconds = min(
                    self.pair_base_lock_seconds * (2 ** min(exponent, 16)),
                    self.pair_max_lock_seconds,
                )
                pair_state.locked_until = now + lock_seconds
                block = LoginBlock("CUENTA", self._seconds(lock_seconds))

            origin_state = self._origins.setdefault(origin, _OriginState())
            origin_state.last_seen = now
            origin_state.failures.append(now)
            while (
                origin_state.failures
                and now - origin_state.failures[0] > self.origin_window_seconds
            ):
                origin_state.failures.popleft()
            if len(origin_state.failures) >= self.origin_max_failures:
                origin_state.locked_until = now + self.origin_lock_seconds
                origin_state.failures.clear()
                block = LoginBlock("ORIGEN", self._seconds(self.origin_lock_seconds))
            return block

    def register_success(self, origin: str, account: str) -> None:
        with self._lock:
            self._pairs.pop((origin, account), None)

    def reset_account(self, account: str) -> None:
        """Olvida los bloqueos de una cuenta (p. ej. tras cambiar su PIN)."""
        with self._lock:
            for key in [key for key in self._pairs if key[1] == account]:
                del self._pairs[key]

    def reset(self) -> None:
        with self._lock:
            self._pairs.clear()
            self._origins.clear()

    def _prune(self, now: float) -> None:
        if len(self._pairs) + len(self._origins) < self.max_entries:
            return
        for store in (self._pairs, self._origins):
            stale = [
                key
                for key, state in store.items()
                if state.locked_until <= now
                and now - state.last_seen > self.idle_ttl_seconds
            ]
            for key in stale:
                del store[key]
        # Si aún se excede (ataque con muchos orígenes), descarta los más antiguos.
        for store in (self._pairs, self._origins):
            overflow = len(store) - self.max_entries // 4
            if overflow > 0:
                for key in sorted(store, key=lambda k: store[k].last_seen)[:overflow]:
                    del store[key]

    @staticmethod
    def _seconds(value: float) -> int:
        return max(1, int(value + 0.999))


login_rate_limiter = LoginRateLimiter()


def staff_account_key(role: str, business_slug: str | None) -> str:
    return "ADMINISTRADOR" if role == "ADMINISTRADOR" else f"ENCARGADO:{business_slug or ''}"
