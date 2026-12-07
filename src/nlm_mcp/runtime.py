"""Estado compartido y helpers de servidor reutilizados por varias tools."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .backend import Backend
from .config import Settings
from .errors import describe
from .state import AppState
from .validators import UserError, clamp, resolve_export_dir, validate_id, validate_ids, validate_text

log = logging.getLogger("nlm_mcp")


@dataclass
class ServerRuntime:
    """Dependencias y helpers compartidos por los módulos de herramientas."""

    settings: Settings
    state: AppState
    backend: Backend
    strict_args: bool

    async def titles(self, notebook_id: str) -> dict[str, str]:
        try:
            return {s.id: s.title for s in await self.state.run(self.backend.list_sources(notebook_id))}
        except Exception:  # noqa: BLE001 - los títulos son un extra, no deben tumbar la respuesta
            return {}

    async def ready_sources(
        self, nb: str, source_ids: list[str] | None, auto_sync: bool
    ) -> tuple[list[Any], int, list[dict[str, str]], list[str]]:
        """(fuentes listas, descargadas ahora, errores de descarga, ids que aún no están listas)."""
        infos = await self.state.run(self.backend.list_sources(nb))
        ids = set(validate_ids(source_ids) or [])
        ready = [s for s in infos if s.status == "ready" and (not ids or s.id in ids)]
        sin_listar = [s.id for s in infos if s.status != "ready" and (not ids or s.id in ids)]
        synced, errors = (await self.state.ensure_cached(nb, [s.id for s in ready])) if auto_sync else (0, [])
        return ready, synced, errors, sin_listar

    async def targets(
        self, notebook_id: str | None, notebook_ids: list[str] | None, max_notebooks: int
    ) -> list[dict[str, Any]]:
        """Notebooks a recorrer: una concreta, las indicadas o todas las de la cuenta (con tope).

        `title` vacío en modo de una sola notebook: ahí el origen ya lo conoce quien llama y
        evitamos un RPC extra solo para etiquetar."""
        if notebook_id:
            return [{"notebook_id": validate_id(notebook_id, "notebook_id"), "title": ""}]
        tope = clamp(max_notebooks, 1, 50)
        if notebook_ids:
            ids = list(dict.fromkeys(validate_id(nb, "notebook_id") for nb in notebook_ids))
            return [{"notebook_id": nb, "title": ""} for nb in ids[:tope]]
        infos = await self.state.run(self.backend.list_notebooks())
        return [{"notebook_id": n.id, "title": n.title} for n in infos[:tope]]

    def scope_ids(self, source_ids: list[str] | None, notebook_id: str | None) -> None:
        """`source_ids` solo tiene sentido dentro de una notebook concreta."""
        if source_ids and not notebook_id:
            raise UserError(
                "source_ids solo tiene sentido con notebook_id: indica la notebook o quita el filtro."
            )

    async def sweep(
        self,
        targets: list[dict[str, Any]],
        source_ids: list[str] | None,
        auto_sync: bool,
        scan: Callable[[str, list[Any], float | None], tuple[list[dict[str, Any]], int]],
        tool: str,
        scan_timeout: float | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Recorre las notebooks en paralelo aislando los fallos de cada una.

        `scan` es la parte local y síncrona (leer la caché, indexar, buscar): se ejecuta en un hilo
        para no bloquear el bucle de eventos, ya que el trabajo local no se puede esperar de verdad.
        Devuelve (filas con su notebook de origen, métricas comunes) para que ninguna herramienta
        vuelva a reimplementar el aislamiento de errores ni los contadores."""
        downloaded = sources_searched = sources_ready = 0
        sin_listar: list[str] = []
        download_errors: list[dict[str, str]] = []
        notebook_errors: list[dict[str, str]] = []
        timed_out_notebooks: list[str] = []

        async def one(target: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
            nonlocal downloaded, sources_searched, sources_ready
            nb = target["notebook_id"]
            try:
                ready, synced, errors, no_listas = await self.ready_sources(nb, source_ids, auto_sync)
                downloaded += synced
                sources_ready += len(ready)
                sin_listar.extend(no_listas)
                download_errors.extend({"notebook_id": nb, **e} for e in errors)
                deadline = time.monotonic() + scan_timeout if scan_timeout is not None else None
                filas, searched = await asyncio.to_thread(scan, nb, ready, deadline)
                if deadline is not None and time.monotonic() > deadline:
                    timed_out_notebooks.append(nb)
                sources_searched += searched
                return [
                    {"notebook_id": nb, "notebook_title": target["title"] or None, **fila} for fila in filas
                ], True
            except Exception as exc:  # noqa: BLE001 - una notebook con problemas no aborta el barrido
                ref = uuid.uuid4().hex[:8]
                log.exception("ref=%s fallo barriendo la notebook %s en %s", ref, nb, tool)
                notebook_errors.append({"notebook_id": nb, "error": describe(exc), "ref": ref})
                return [], False

        por_notebook = await asyncio.gather(*(one(t) for t in targets))
        escaneadas = [t["notebook_id"] for t, (_filas, ok) in zip(targets, por_notebook, strict=True) if ok]
        metricas: dict[str, Any] = {
            "notebooks_requested": len(targets),
            "notebooks_scanned": len(escaneadas),
            # Sin esto, un barrido con `max_notebooks` no dice qué recorrió: no se puede juzgar un
            # contador que no cuadre (ni saber si la notebook que te interesa entró en el tope).
            "notebooks_scanned_ids": escaneadas,
            "sources_searched": sources_searched,
            "sources_ready": sources_ready,
            "sources_not_ready": len(sin_listar),
            "downloaded_now": downloaded,
            "download_errors": download_errors,
            "notebook_errors": notebook_errors,
        }
        if timed_out_notebooks:
            metricas["timed_out_notebooks"] = timed_out_notebooks
        return [fila for filas, _ok in por_notebook for fila in filas], metricas

    async def artifact_type(self, nb: str, aid: str) -> str | None:
        """Tipo del artefacto, para explicar por qué `read_report` no pudo leerlo."""
        try:
            for art in await self.state.run(self.backend.list_artifacts(nb)):
                if art.id == aid:
                    return art.type
        except Exception:  # noqa: BLE001 - es un extra del mensaje de error: nunca debe taparlo
            log.debug("no se pudo listar los artefactos de %s al explicar el fallo", nb, exc_info=True)
        return None

    def cache_overview(self) -> dict[str, Any]:
        """Resumen local de la caché por notebook: cero red, cero cuota."""
        root = self.state.cache.root
        notebooks_out: list[dict[str, Any]] = []
        total_chars = total_sources = 0
        for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
            nb = d.name
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", nb):
                continue
            ids = self.state.cache.cached_ids(nb)
            chars = sum(count for sid in ids if (count := self.state.cache.char_count(nb, sid)) is not None)
            ages: list[float] = []
            for sid in ids:
                age = self.state.cache.age_seconds(nb, sid)
                if age is not None:
                    ages.append(age)
            notebooks_out.append(
                {
                    "notebook_id": nb,
                    "cached_sources": len(ids),
                    "chars": chars,
                    "oldest_age_seconds": round(max(ages)) if ages else None,
                }
            )
            total_sources, total_chars = total_sources + len(ids), total_chars + chars
        return {
            "mode": "cache",
            "notebooks": notebooks_out,
            "totals": {"notebooks": len(notebooks_out), "sources": total_sources, "chars": total_chars},
            "untrusted_content": False,
        }

    def export_dir(self, notebook_id: str, directory: str | None) -> Path:
        """Carpeta destino: dentro del workspace del proyecto, o la indicada por el agente."""
        if directory is None:
            return self.settings.export_root / notebook_id
        return resolve_export_dir(validate_text(directory, "directory", 500), self.settings)
