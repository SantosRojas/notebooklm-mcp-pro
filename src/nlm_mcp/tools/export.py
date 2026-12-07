"""Exportación incremental de notebooks y fuentes a Markdown."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..cache import atomic_write, private_mkdir
from ..common import (
    _LOCAL_WRITE,
    NotebookId,
    _export_prefix,
    _front_matter,
    _record_export_dir,
    _slug,
)
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import UserError, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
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
