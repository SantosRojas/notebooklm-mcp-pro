"""Exportación a disco de fuentes Markdown y artefactos generados."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..backend import (
    ARTIFACT_BINARY_TYPES,
    ARTIFACT_READ_EXTENSIONS,
    DEFAULT_ARTIFACT_MAX_BYTES,
    MAX_ARTIFACT_MAX_BYTES,
)
from ..cache import atomic_write, atomic_write_bytes, private_mkdir
from ..common import (
    _LOCAL_WRITE,
    NotebookId,
    _export_prefix,
    _front_matter,
    _record_export_dir,
    _slug,
)
from ..errors import ArtifactSizeLimitError, guard, is_artifact_not_ready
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

    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def save_artifact(
        notebook_id: NotebookId,
        artifact_id: Annotated[str, Field(description="ID del artefacto (obtenlo con list_artifacts).")],
        directory: Annotated[
            str | None,
            Field(
                description="Carpeta destino dentro del workspace del proyecto (por defecto "
                "`.notebooklm/exports/<notebook>`; una ruta relativa cuelga del workspace)."
            ),
        ] = None,
        max_bytes: Annotated[
            int | None,
            Field(
                description="Límite para audio, vídeo, infografías y presentaciones. Por defecto 20 MiB; "
                "máximo 50 MiB.",
                ge=1,
                le=MAX_ARTIFACT_MAX_BYTES,
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Descarga un artefacto a disco (audio, vídeo, PDF, informe...) sin devolverlo al contexto.

        Los adjuntos binarios se escriben tal cual, así que un audio o un vídeo no viajan como base64
        por MCP. `directory` elige el destino dentro del workspace; el nombre se deriva del título y
        del ID del artefacto y no puede salir de esa carpeta."""
        nb, aid = validate_id(notebook_id, "notebook_id"), validate_id(artifact_id, "artifact_id")
        items = await runtime.state.run(runtime.backend.list_artifacts(nb))
        artifact = next((item for item in items if item.id == aid), None)
        if artifact is None:
            raise UserError("El artefacto no existe en este notebook (consúltalo con list_artifacts).")
        kind = artifact.type.casefold()
        extension = ARTIFACT_READ_EXTENSIONS.get(kind)
        if extension is None:
            raise UserError(
                f"El artefacto {aid} es de tipo «{artifact.type}» y no tiene una representación descargable. "
                "Se admiten report, quiz, flashcards, mind_map, data_table, audio, video, infographic "
                "y slide_deck."
            )
        is_binary = kind in ARTIFACT_BINARY_TYPES
        if not is_binary and max_bytes is not None:
            raise UserError("max_bytes solo se aplica a audio, vídeo, infografías y presentaciones.")
        limit = (max_bytes or DEFAULT_ARTIFACT_MAX_BYTES) if is_binary else None
        out_dir = runtime.export_dir(nb, directory)
        private_mkdir(out_dir)
        if directory is not None:
            _record_export_dir(runtime.state, nb, out_dir)
        try:
            content = await runtime.state.run(
                runtime.backend.read_artifact(nb, aid, artifact.type, limit), timeout_factor=2
            )
        except ArtifactSizeLimitError as exc:
            raise UserError(
                f"El artefacto pesa {exc.size_bytes} bytes y supera el límite de {exc.limit_bytes} bytes. "
                f"Reintenta con max_bytes (máximo {MAX_ARTIFACT_MAX_BYTES} bytes)."
            ) from None
        except Exception as exc:  # noqa: BLE001 - solo se traduce el estado conocido de artefacto
            if not is_artifact_not_ready(exc):
                raise
            raise UserError(
                f"El artefacto {aid} (tipo «{artifact.type}») todavía no está disponible. "
                "Reintenta cuando termine la generación."
            ) from None
        if limit is not None and len(content.data) > limit:
            raise UserError(
                f"El artefacto pesa {len(content.data)} bytes y supera el límite de {limit} bytes. "
                f"Reintenta con max_bytes (máximo {MAX_ARTIFACT_MAX_BYTES} bytes)."
            )
        name = f"{_slug(artifact.title)}__{aid[:8]}{extension}"
        atomic_write_bytes(out_dir / name, content.data)
        runtime.state.audit.record("save_artifact", notebook=nb, artifact=aid, bytes=len(content.data))
        return {
            "notebook_id": nb,
            "artifact_id": aid,
            "title": artifact.title,
            "type": artifact.type,
            "format": content.format,
            "directory": str(out_dir),
            "file": name,
            "size_bytes": len(content.data),
        }
