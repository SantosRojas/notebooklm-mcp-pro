"""Caché en disco de fuentes en Markdown.

Layout:  <cache_dir>/notebooks/<notebook_id>/<source_id>.md   (contenido)
                                              <source_id>.meta.json (título, url, fecha)

* Un archivo de metadatos por fuente => sin índice compartido => sin condiciones de carrera
  entre varios procesos del servidor.
* Escrituras atómicas (tmp + os.replace); permisos 0700/0600 (el contenido es privado).
* ttl == 0 desactiva la caché (siempre se vuelve a pedir).
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from .models import SourceContent
from .validators import validate_id


def private_mkdir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    # En Windows os.chmod puede tocar las ACL del usuario (Python 3.13+): solo en POSIX.
    if os.name != "nt":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


def atomic_write(path: Path, data: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
        # En Windows os.chmod puede tocar las ACL del usuario (Python 3.13+): solo en POSIX.
        if os.name != "nt":
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Escritura atómica de adjuntos binarios: no decodifica ni normaliza los bytes."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.name != "nt":
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class SourceCache:
    def __init__(self, root: Path, ttl: int) -> None:
        self.root = Path(root) / "notebooks"
        self.ttl = ttl

    # ── rutas ──
    def _nb_dir(self, notebook_id: str) -> Path:
        return self.root / validate_id(notebook_id, "notebook_id")

    def _md(self, notebook_id: str, source_id: str) -> Path:
        return self._nb_dir(notebook_id) / f"{validate_id(source_id, 'source_id')}.md"

    def _meta(self, notebook_id: str, source_id: str) -> Path:
        return self._nb_dir(notebook_id) / f"{validate_id(source_id, 'source_id')}.meta.json"

    # ── API ──
    def _read_meta(self, notebook_id: str, source_id: str) -> dict[str, Any]:
        """Metadatos como dict; cualquier corrupción se trata como caché vacía.

        El archivo lo escribe este servidor, pero puede quedar a medias tras un corte,
        editarlo una persona o venir de una versión anterior. Un metadato inválido no
        debe tumbar una tool: simplemente se considera que no hay caché.
        """
        try:
            info = json.loads(self._meta(notebook_id, source_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return info if isinstance(info, dict) else {}

    @staticmethod
    def _fetched_at(info: dict[str, Any]) -> float | None:
        value = info.get("fetched_at")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    def get(self, notebook_id: str, source_id: str, *, allow_stale: bool = False) -> SourceContent | None:
        if self.ttl == 0 and not allow_stale:
            return None
        try:
            content = self._md(notebook_id, source_id).read_text(encoding="utf-8")
        except OSError:
            return None
        info = self._read_meta(notebook_id, source_id)
        if not allow_stale:
            fetched_at = self._fetched_at(info)
            if fetched_at is None or (time.time() - fetched_at) > self.ttl:
                return None
        return SourceContent(
            source_id=source_id,
            title=info.get("title", ""),
            content=content,
            char_count=len(content),
            url=info.get("url"),
        )

    def put(self, notebook_id: str, item: SourceContent) -> None:
        private_mkdir(self._nb_dir(notebook_id))
        atomic_write(self._md(notebook_id, item.source_id), item.content)
        atomic_write(
            self._meta(notebook_id, item.source_id),
            json.dumps(
                {
                    "title": item.title,
                    "url": item.url,
                    "char_count": len(item.content),
                    "fetched_at": time.time(),
                }
            ),
        )

    def cached_ids(self, notebook_id: str) -> list[str]:
        d = self._nb_dir(notebook_id)
        if not d.is_dir():
            return []
        # Los temporales de atomic_write (.tmp-*.md) pueden quedar tras un corte de energía;
        # su nombre no es un ID válido y haría fallar invalidate() en el siguiente sync().
        return sorted(p.stem for p in d.glob("*.md") if not p.name.startswith("."))

    def age_seconds(self, notebook_id: str, source_id: str) -> float | None:
        fetched_at = self._fetched_at(self._read_meta(notebook_id, source_id))
        if fetched_at is None:
            return None
        return max(0.0, time.time() - fetched_at)

    def char_count(self, notebook_id: str, source_id: str) -> int | None:
        """Lee el tamaño desde metadatos; calcula el valor para cachés anteriores."""
        info = self._read_meta(notebook_id, source_id)
        count = info.get("char_count")
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            return count
        try:
            return len(self._md(notebook_id, source_id).read_text(encoding="utf-8"))
        except OSError:
            return None

    def invalidate(self, notebook_id: str, source_id: str | None = None) -> None:
        if source_id is None:
            shutil.rmtree(self._nb_dir(notebook_id), ignore_errors=True)
            return
        for p in (self._md(notebook_id, source_id), self._meta(notebook_id, source_id)):
            try:
                p.unlink()
            except FileNotFoundError:
                pass

    def signature(self, notebook_id: str, source_ids: list[str]) -> tuple[tuple[str, int], ...]:
        """Huella barata (id, mtime_ns) para saber si un índice en memoria sigue vigente."""
        sig = []
        for sid in sorted(source_ids):
            try:
                sig.append((sid, self._md(notebook_id, sid).stat().st_mtime_ns))
            except OSError:
                continue
        return tuple(sig)
