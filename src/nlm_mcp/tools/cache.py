"""Caché local, sincronización y exportación Markdown."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from datetime import datetime, timezone
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import bm25, mdtools
from ..cache import atomic_write, private_mkdir
from ..common import (
    _LOCAL_DESTRUCTIVE,
    _LOCAL_WRITE,
    NotebookId,
    _export_prefix,
    _front_matter,
    _pop_export_dirs,
    _record_export_dir,
    _slug,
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

    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def export_markdown(
        notebook_id: NotebookId,
        source_id: Annotated[
            str | None,
            Field(description="Exporta solo esta fuente. Omitir = exporta el notebook completo."),
        ] = None,
        directory: Annotated[
            str | None,
            Field(
                description="Carpeta destino dentro del workspace del proyecto (por defecto "
                "`.notebooklm/exports/<notebook>`; una ruta relativa cuelga del workspace)."
            ),
        ] = None,
        force: Annotated[
            bool, Field(description="Notebook completo: reescribe todo aunque no haya cambiado.")
        ] = False,
        refresh: Annotated[
            bool, Field(description="Una fuente: vuelve a descargarla de NotebookLM antes de escribir.")
        ] = False,
    ) -> dict[str, Any]:
        """Exporta a `.md` (con front matter) un notebook completo o una sola fuente.

        Notebook completo (incremental): solo reescribe las fuentes cuyo Markdown cambió —el resto
        conserva su `exported_at`—, deja `INDEX.md` + `.manifest.json` y borra los `.md` de fuentes
        que ya no existen (`force` reescribe todo). Una sola fuente: escribe ese documento y, con
        `refresh`, lo vuelve a descargar antes. `directory` elige el destino; los archivos quedan
        listos para las herramientas de archivos del agente."""
        nb = validate_id(notebook_id, "notebook_id")
        out_dir = runtime.export_dir(nb, directory)
        private_mkdir(out_dir)
        if directory is not None:
            _record_export_dir(runtime.state, nb, out_dir)
        exported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        infos = {s.id: s for s in await runtime.state.run(runtime.backend.list_sources(nb))}

        if source_id is not None:  # ── una sola fuente ──
            sid = validate_id(source_id, "source_id")
            if sid not in infos:
                raise UserError("La fuente no existe en este notebook (obtén los IDs con list_sources).")
            item, _ = await runtime.state.fetch_markdown(nb, sid, force=refresh)
            info = infos[sid]
            name = f"{_slug(info.title)}__{sid[:8]}.md"
            atomic_write(out_dir / name, _front_matter(info, nb, sid, exported_at) + item.content)
            runtime.state.audit.record("export_markdown", notebook=nb, source=sid, chars=len(item.content))
            return {
                "mode": "source",
                "directory": str(out_dir),
                "file": name,
                "title": info.title,
                "source_id": sid,
                "chars": len(item.content),
            }

        report = await runtime.state.sync(nb, force=force)
        manifest_path = out_dir / ".manifest.json"
        previos: dict[str, dict[str, str]] = {}
        legacy: dict[str, str] = {}
        # El manifiesto es el registro de lo que escribió esta herramienta: manda tanto para
        # decidir qué reescribir como para saber qué archivos son nuestros (y solo esos se borran).
        if manifest_path.is_file():
            try:
                stored = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    for key, value in stored.items():
                        if not isinstance(key, str):
                            continue
                        if (
                            isinstance(value, dict)
                            and isinstance(value.get("file"), str)
                            and isinstance(value.get("sha256"), str)
                        ):
                            previos[key] = {"file": value["file"], "sha256": value["sha256"]}
                        elif isinstance(value, str):
                            prefix = _export_prefix(key)
                            matches = [sid for sid in infos if prefix and sid.startswith(prefix)]
                            if len(matches) == 1:
                                previos[matches[0]] = {"file": key, "sha256": value}
                            elif prefix is not None:
                                legacy[key] = value
            except (OSError, ValueError):  # manifiesto corrupto: se reexporta todo
                previos = {}
        files: list[dict[str, Any]] = []
        index_lines = [f"# Índice del notebook {nb}", ""]
        digests: dict[str, dict[str, str] | str] = {}
        written = unchanged = 0
        for sid in runtime.state.cache.cached_ids(nb):
            cached = runtime.state.cache.get(nb, sid, allow_stale=True)
            if cached is None or sid not in infos:
                continue
            info = infos[sid]
            name = f"{_slug(info.title)}__{sid[:8]}.md"
            digest = hashlib.sha256(cached.content.encode("utf-8")).hexdigest()
            previous = previos.get(sid)
            if force or previous is None or previous["file"] != name or previous["sha256"] != digest:
                atomic_write(out_dir / name, _front_matter(info, nb, sid, exported_at) + cached.content)
                written += 1
            else:
                unchanged += 1
            digests[sid] = {"file": name, "sha256": digest}
            files.append({"source_id": sid, "title": info.title, "file": name, "chars": len(cached.content)})
            index_lines.append(f"- [{info.title}]({name})")

        exported_ids = {item["source_id"] for item in files}
        current_files = {item["source_id"]: item["file"] for item in files}
        removed = 0
        for sid, previous in previos.items():
            name = previous["file"]
            if _export_prefix(name) is None:
                continue
            if sid in exported_ids:
                if current_files[sid] == name:
                    continue
                fichero = out_dir / name
                if fichero.is_file():
                    fichero.unlink()
                    removed += 1
                continue
            if sid in infos:
                digests[sid] = previous
            else:
                fichero = out_dir / name
                if fichero.is_file():
                    fichero.unlink()
                    removed += 1

        for name, digest in legacy.items():
            prefix = _export_prefix(name)
            if prefix is None:
                continue
            if any(sid.startswith(prefix) for sid in infos):
                digests[name] = digest
            else:
                fichero = out_dir / name
                if fichero.is_file():
                    fichero.unlink()
                    removed += 1

        # Solo se eliminan archivos reconocidos en el manifiesto; los ajenos se conservan.
        exportados = exported_ids
        not_written = sorted(
            sid for sid, info in infos.items() if info.status == "ready" and sid not in exportados
        )
        if not_written:
            index_lines.append(
                f"\n> Sin exportar ({len(not_written)} fuente(s) lista(s) sin Markdown): {', '.join(not_written)}"
            )
        atomic_write(out_dir / "INDEX.md", "\n".join(index_lines) + "\n")
        atomic_write(manifest_path, json.dumps(digests, ensure_ascii=False))
        runtime.state.audit.record("export_markdown", notebook=nb, files=len(files), written=written)
        return {
            "mode": "notebook",
            "directory": str(out_dir),
            "files_count": len(files),
            "written": written,
            "unchanged": unchanged,
            "removed": removed,
            "not_written": not_written,
            "files": files,
            "sync": report,
        }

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
