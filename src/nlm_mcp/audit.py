"""Registro de auditoría (JSONL) de operaciones de escritura y destructivas.

Nunca guarda contenido: solo longitud y huella SHA-256 truncada. Nunca lanza excepciones.
El archivo rota por tamaño: audit.jsonl -> audit.jsonl.1 (se conserva una generación).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("nlm_mcp.audit")
_REDACT = {"content", "text", "instructions"}
_DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB
# Serializa los hilos del mismo proceso; el lock del sistema cubre a los demás procesos.
_THREAD_LOCK = threading.Lock()


def _acquire(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        _msvcrt: Any = msvcrt  # typeshed en Linux no declara locking/LK_LOCK
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")  # msvcrt no bloquea más allá del final del archivo
        os.lseek(fd, 0, os.SEEK_SET)
        _msvcrt.locking(fd, _msvcrt.LK_LOCK, 1)
    else:
        import fcntl

        _fcntl: Any = fcntl  # typeshed en Windows no declara flock/LOCK_EX
        _fcntl.flock(fd, _fcntl.LOCK_EX)


def _release(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        _msvcrt: Any = msvcrt  # typeshed en Linux no declara locking/LK_UNLCK
        os.lseek(fd, 0, os.SEEK_SET)
        _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        _fcntl: Any = fcntl  # typeshed en Windows no declara flock/LOCK_UN
        _fcntl.flock(fd, _fcntl.LOCK_UN)


@contextmanager
def _locked(path: Path) -> Iterator[None]:
    """Lock exclusivo sobre un archivo aparte: el log rota (se renombra) mientras está tomado."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_LOCK:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            _acquire(fd)
            try:
                yield
            finally:
                _release(fd)
        finally:
            os.close(fd)


def sanitize_url(url: str) -> str:
    """URL sin credenciales, query ni fragmento: la auditoría no debe guardar tokens."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        try:
            port = parts.port
        except ValueError:  # puerto no numérico: se omite en vez de romper la auditoría
            port = None
        if port:
            host = f"{host}:{port}"
        return f"{parts.scheme}://{host}{parts.path}"
    except ValueError:
        return url.split("?", 1)[0].split("#", 1)[0]


class AuditLog:
    def __init__(self, path: Path, max_bytes: int = _DEFAULT_MAX_BYTES) -> None:
        self.path = Path(path)
        self.lock_path = Path(str(self.path) + ".lock")
        self.max_bytes = max(65536, int(max_bytes))  # con menos de 64 KiB la rotación no tiene sentido

    def _rotate_if_needed(self) -> None:
        """Pasa el log actual a .1 (sobrescribe la generación anterior) si supera el límite."""
        try:
            if self.path.stat().st_size < self.max_bytes:
                return
            rotated = self.path.with_suffix(self.path.suffix + ".1")
            os.replace(self.path, rotated)
            log.info("Registro de auditoría rotado a %s", rotated)
        except OSError:
            pass  # la rotación es un detalle operativo: nunca rompe el registro en curso

    def record(self, tool: str, **fields: Any) -> None:
        entry: dict[str, Any] = {"ts": round(time.time(), 3), "tool": tool}
        for key, value in fields.items():
            if key in _REDACT and isinstance(value, str):
                entry[key] = {"len": len(value), "sha256": hashlib.sha256(value.encode()).hexdigest()[:12]}
            elif key == "url" and isinstance(value, str):
                entry[key] = sanitize_url(value)
            else:
                entry[key] = value
        try:
            # El lock cubre comprobar tamaño, rotar y escribir: dos procesos no pueden
            # rotar a la vez ni perder la entrada del otro entre el rename y el append.
            with _locked(self.lock_path):
                self._rotate_if_needed()
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                with os.fdopen(fd, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        except Exception:  # noqa: BLE001 - auditar nunca debe romper la herramienta
            log.warning("No se pudo escribir el registro de auditoría en %s", self.path)
