"""Caché local: métricas, sincronización y borrado."""

from __future__ import annotations

import asyncio
import shutil
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import bm25, mdtools
from ..common import (
    _LOCAL_DESTRUCTIVE,
    _LOCAL_WRITE,
    NotebookId,
    _pop_export_dirs,
)
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import UserError, clamp, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def source_stats(
        notebook_id: Annotated[
            str | None,
            Field(description="Notebook a medir. Omitir = resumen de toda la caché local."),
        ] = None,
        source_ids: Annotated[
            list[str] | None, Field(description="Limita las métricas a estas fuentes (requiere notebook_id).")
        ] = None,
        terms: Annotated[
            int, Field(description="Cuántos términos dominantes devolver por fuente (1-30).")
        ] = 12,
        auto_sync: Annotated[bool, Field(description="Descarga a la caché las fuentes que falten.")] = True,
    ) -> dict[str, Any]:
        """Radiografía local de las fuentes: tamaño, palabras, encabezados y términos dominantes.

        Sin `notebook_id` resume la caché entera por notebook (fuentes, caracteres y antigüedad),
        sin red ni cuota: es la vista para decidir `sync_notebook` o `clear_cache`. Con
        `notebook_id` mide fuente a fuente; con `auto_sync=False` mide solo lo ya cacheado y
        lista el resto en `not_cached`."""
        if notebook_id is None:
            runtime.scope_ids(source_ids, notebook_id)
            return await asyncio.to_thread(runtime.cache_overview)
        nb = validate_id(notebook_id, "notebook_id")
        ready, synced, download_errors, not_ready = await runtime.ready_sources(nb, source_ids, auto_sync)
        tope = clamp(terms, 1, 30)

        def measure() -> tuple[list[dict[str, Any]], list[str]]:
            rows: list[dict[str, Any]] = []
            missing: list[str] = []
            for s in ready:
                item = runtime.state.cache.get(nb, s.id, allow_stale=True)
                if item is None:
                    missing.append(s.id)
                    continue
                heads = mdtools.outline(item.content)
                rows.append(
                    {
                        "source_id": s.id,
                        "title": item.title or s.title,
                        "type": s.type,
                        "chars": len(item.content),
                        "words": len(item.content.split()),
                        "headings": len(heads),
                        "top_terms": bm25.top_terms(item.content, tope),
                        "cache_age_seconds": round(runtime.state.cache.age_seconds(nb, s.id) or 0),
                    }
                )
            return rows, missing

        rows, not_cached = await asyncio.to_thread(measure)
        return {
            "mode": "notebook",
            "notebook_id": nb,
            "sources": rows,
            "not_cached": not_cached,
            "not_ready": not_ready,
            "totals": {
                "sources_ready": len(ready),
                "sources_measured": len(rows),
                "chars": sum(r["chars"] for r in rows),
                "words": sum(r["words"] for r in rows),
            },
            "downloaded_now": synced,
            "download_errors": download_errors,
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def sync_notebook(
        notebook_id: NotebookId,
        force: Annotated[
            bool, Field(description="Vuelve a descargar todo aunque la caché esté vigente.")
        ] = False,
    ) -> dict[str, Any]:
        """Descarga todas las fuentes del notebook en Markdown a la caché local (habilita keyword_search/grep sin esperas)."""
        return await runtime.state.sync(validate_id(notebook_id, "notebook_id"), force=force)

    @mcp.tool(annotations=_LOCAL_DESTRUCTIVE)
    @guard
    async def clear_cache(
        notebook_id: NotebookId | None = None,
        purge_all: Annotated[
            bool, Field(description="Vacía la caché y exportaciones de TODOS los notebooks.")
        ] = False,
    ) -> dict[str, Any]:
        """Borra la caché local y las exportaciones (no toca nada en NotebookLM).

        `purge_all=True` vacía por completo el estado local (útil antes de un refresco
        masivo); en ese caso no se requiere notebook_id. Las carpetas elegidas con
        `export_markdown(directory=...)` **no se borran** (son carpetas del proyecto):
        se devuelven en `custom_exports_kept`."""
        if purge_all:
            purged: list[str] = []
            if runtime.state.cache.root.is_dir():
                for d in runtime.state.cache.root.iterdir():
                    if not d.is_dir():
                        continue
                    try:
                        runtime.state.cache.invalidate(d.name)  # validate_id rechaza basura
                        purged.append(d.name)
                    except UserError:
                        continue  # nombre de carpeta ajeno al esquema: no toca
            if runtime.settings.export_root.is_dir():
                # Solo carpetas con nombre de notebook: no borra archivos ajenos que el usuario
                # haya puesto en NLM_EXPORT_ROOT.
                for d in runtime.settings.export_root.iterdir():
                    if not d.is_dir():
                        continue
                    try:
                        validate_id(d.name)
                    except UserError:
                        continue
                    shutil.rmtree(d, ignore_errors=True)
            custom = _pop_export_dirs(runtime.state, None)
            runtime.state.audit.record("cache_purge_all", notebooks=len(purged))
            return {"purge_all": True, "notebooks": purged, "cleared": True, "custom_exports_kept": custom}
        if notebook_id is None:
            raise UserError("Indica notebook_id o purge_all=True; no un clear_cache ambiguo.")
        nb = validate_id(notebook_id, "notebook_id")
        runtime.state.cache.invalidate(nb)
        shutil.rmtree(runtime.settings.export_root / nb, ignore_errors=True)
        custom = _pop_export_dirs(runtime.state, nb)
        runtime.state.audit.record("cache_clear", notebook_id=nb)
        return {"notebook_id": nb, "cleared": True, "custom_exports_kept": custom}
