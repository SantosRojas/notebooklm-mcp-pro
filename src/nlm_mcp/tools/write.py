"""Escritura controlada y borrado: solo si el operador habilitó cada modo."""

from __future__ import annotations

import base64
import binascii
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..backend import REPORT_FORMATS
from ..common import (
    _DESTRUCTIVE,
    _MAX_NOTE,
    _MAX_SOURCE_BYTES,
    _MAX_TEXT_SOURCE,
    _WRITE,
    NotebookId,
    SourceId,
    _with_density_warning,
)
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import (
    UserError,
    resolve_upload_path,
    validate_id,
    validate_ids,
    validate_text,
    validate_upload_filename,
)


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    if runtime.settings.writable:

        @mcp.tool(annotations=_WRITE)
        @guard
        async def create_notebook(
            title: Annotated[str, Field(description="Título del notebook nuevo.")],
        ) -> dict[str, Any]:
            """Crea un notebook vacío."""
            t = validate_text(title, "title", 200)
            nb = await runtime.state.run(runtime.backend.create_notebook(t))
            runtime.state.audit.record("create_notebook", notebook_id=nb.id, title=t)
            return nb.to_dict()

        @mcp.tool(annotations=_WRITE)
        @guard
        async def rename_notebook(
            notebook_id: NotebookId,
            title: Annotated[str, Field(description="Nuevo título del notebook.")],
        ) -> dict[str, Any]:
            """Cambia el título de un notebook (no toca sus fuentes)."""
            nb = validate_id(notebook_id, "notebook_id")
            t = validate_text(title, "title", 200)
            renamed = await runtime.state.run(runtime.backend.rename_notebook(nb, t))
            runtime.state.audit.record("rename_notebook", notebook_id=nb, title=t)
            return renamed.to_dict()

        @mcp.tool(annotations=_WRITE)
        @guard
        async def add_source_url(
            notebook_id: NotebookId,
            url: Annotated[str, Field(description="URL http(s) de una página web o vídeo de YouTube.")],
            wait: Annotated[
                bool,
                Field(description="Espera a que NotebookLM termine de procesar la fuente (puede tardar)."),
            ] = True,
        ) -> dict[str, Any]:
            """Añade una URL como fuente."""
            nb = validate_id(notebook_id, "notebook_id")
            u = validate_text(url, "url", 2048)
            parsed = urlparse(u)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise UserError("Solo se admiten URLs http(s) completas.")
            src = await runtime.state.run(runtime.backend.add_url(nb, u, wait), timeout_factor=4 if wait else 1)
            runtime.state.audit.record("add_source_url", notebook_id=nb, source_id=src.id, url=u)
            return src.to_dict()

        @mcp.tool(annotations=_WRITE)
        @guard
        async def add_source_text(
            notebook_id: NotebookId,
            title: Annotated[str, Field(description="Título de la fuente.")],
            content: Annotated[
                str, Field(description="Texto o Markdown de la fuente (máx. 500 000 caracteres).")
            ],
            wait: Annotated[
                bool,
                Field(description="Espera a que NotebookLM termine de procesar la fuente (puede tardar)."),
            ] = True,
        ) -> dict[str, Any]:
            """Añade texto/Markdown pegado como fuente (p. ej. un resumen o documentación generada)."""
            nb = validate_id(notebook_id, "notebook_id")
            t = validate_text(title, "title", 200)
            body = validate_text(content, "content", _MAX_TEXT_SOURCE)
            src = await runtime.state.run(runtime.backend.add_text(nb, t, body, wait), timeout_factor=4 if wait else 1)
            runtime.state.audit.record("add_source_text", notebook_id=nb, source_id=src.id, title=t, content=body)
            return src.to_dict()

        @mcp.tool(annotations=_WRITE)
        @guard
        async def add_source_file(
            notebook_id: NotebookId,
            path: Annotated[
                str, Field(description="Ruta local del archivo, dentro del workspace del proyecto.")
            ],
            wait: Annotated[
                bool,
                Field(description="Espera a que NotebookLM termine de procesar la fuente (puede tardar)."),
            ] = True,
        ) -> dict[str, Any]:
            """Sube un archivo local (PDF, DOCX, MD, TXT, audio...) como fuente. Solo desde el workspace."""
            nb = validate_id(notebook_id, "notebook_id")
            file_path = resolve_upload_path(path, runtime.settings)
            # El nombre es el del archivo (no la ruta): es el que se materializa y titula la fuente.
            validate_upload_filename(file_path.name)
            src = await runtime.state.run(runtime.backend.add_file(nb, file_path, wait), timeout_factor=6 if wait else 2)
            runtime.state.audit.record("add_source_file", notebook_id=nb, source_id=src.id, file=file_path.name)
            return _with_density_warning(src.to_dict(), file_path.stat().st_size, src.word_count)

        @mcp.tool(annotations=_WRITE)
        @guard
        async def add_source_base64(
            notebook_id: NotebookId,
            filename: Annotated[
                str,
                Field(description="Nombre del archivo, p. ej. 'informe.pdf'. Guía el tipo y el título."),
            ],
            content_base64: Annotated[str, Field(description="Contenido del archivo codificado en base64.")],
            wait: Annotated[
                bool,
                Field(description="Espera a que NotebookLM termine de procesar la fuente (puede tardar)."),
            ] = True,
        ) -> dict[str, Any]:
            """Sube bytes ya en memoria (p. ej. un adjunto de correo) sin escribirlos en el disco del cliente.

            Resuelve el cuello de botella de traficar cientos de KB de base64 por el contexto
            del agente: los bytes van del origen a NotebookLM a través de un temporal efímero.
            """
            nb = validate_id(notebook_id, "notebook_id")
            # Mismas reglas que en add_source_file: el nombre es el que se materializa
            # en el temporal y el que titula la fuente en NotebookLM.
            name = validate_upload_filename(filename)
            if Path(name).name != name or "/" in name or "\\" in name:
                raise UserError("filename debe ser un nombre simple, sin rutas ni separadores.")

            try:
                raw = base64.b64decode(content_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise UserError("content_base64 no es base64 válido.") from exc
            if not raw:
                raise UserError("El archivo está vacío.")
            if len(raw) > _MAX_SOURCE_BYTES:
                raise UserError(
                    f"El archivo pesa {len(raw) // (1024 * 1024)} MB y el máximo es "
                    f"{_MAX_SOURCE_BYTES // (1024 * 1024)} MB."
                )

            # Carpeta temporal única fuera del proyecto: el nombre real se conserva, así
            # NotebookLM titula la fuente "informe.pdf" y no un identificador interno.
            holder = Path(tempfile.mkdtemp(prefix="nlm-transfer-"))
            target = holder / name
            try:
                target.write_bytes(raw)
                src = await runtime.state.run(runtime.backend.add_file(nb, target, wait), timeout_factor=6 if wait else 2)
            finally:
                shutil.rmtree(holder, ignore_errors=True)
            runtime.state.audit.record("add_source_base64", notebook_id=nb, source_id=src.id, file=name)
            return _with_density_warning(src.to_dict(), len(raw), src.word_count)

        @mcp.tool(annotations=_WRITE)
        @guard
        async def rename_source(
            notebook_id: NotebookId,
            source_id: SourceId,
            title: Annotated[str, Field(description="Nuevo título de la fuente.")],
        ) -> dict[str, Any]:
            """Cambia el título de una fuente."""
            nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
            t = validate_text(title, "title", 200)
            await runtime.state.run(runtime.backend.rename_source(nb, sid, t))
            runtime.state.cache.invalidate(nb, sid)
            runtime.state.audit.record("rename_source", notebook_id=nb, source_id=sid, title=t)
            return {"source_id": sid, "title": t}

        @mcp.tool(annotations=_WRITE)
        @guard
        async def create_note(
            notebook_id: NotebookId,
            title: Annotated[str, Field(description="Título de la nota.")],
            content: Annotated[str, Field(description="Contenido de la nota (máx. 100 000 caracteres).")],
        ) -> dict[str, Any]:
            """Crea una nota en el notebook."""
            nb = validate_id(notebook_id, "notebook_id")
            t = validate_text(title, "title", 200)
            body = validate_text(content, "content", _MAX_NOTE)
            note = await runtime.state.run(runtime.backend.create_note(nb, t, body))
            runtime.state.audit.record("create_note", notebook_id=nb, note_id=note.id, title=t, content=body)
            return {"id": note.id, "title": note.title}

        @mcp.tool(annotations=_WRITE)
        @guard
        async def update_note(
            notebook_id: NotebookId,
            note_id: Annotated[str, Field(description="ID de la nota (obtén el ID con list_notes).")],
            title: Annotated[str, Field(description="Nuevo título de la nota.")],
            content: Annotated[
                str, Field(description="Nuevo contenido; reemplaza el anterior (máx. 100 000 caracteres).")
            ],
        ) -> dict[str, Any]:
            """Reemplaza el título y el contenido de una nota existente."""
            nb, nid = validate_id(notebook_id, "notebook_id"), validate_id(note_id, "note_id")
            t = validate_text(title, "title", 200)
            body = validate_text(content, "content", _MAX_NOTE)
            await runtime.state.run(runtime.backend.update_note(nb, nid, t, body))
            runtime.state.audit.record("update_note", notebook_id=nb, note_id=nid, title=t, content=body)
            return {"id": nid, "title": t}

        @mcp.tool(annotations=_WRITE)
        @guard
        async def generate_report(
            notebook_id: NotebookId,
            report_format: Annotated[
                str, Field(description=f"Uno de: {', '.join(REPORT_FORMATS)}.")
            ] = "briefing_doc",
            source_ids: Annotated[
                list[str] | None, Field(description="Restringe el informe a estas fuentes.")
            ] = None,
            language: Annotated[
                str | None,
                Field(description="Código de idioma (es, en, pt...). Por defecto NLM_DEFAULT_LANGUAGE."),
            ] = None,
            instructions: Annotated[
                str | None,
                Field(description="Obligatorio con 'custom'; en otros formatos, indicaciones extra."),
            ] = None,
        ) -> dict[str, Any]:
            """Inicia la generación de un informe. Es asíncrona: consulta get_generation_status y luego read_report."""
            nb = validate_id(notebook_id, "notebook_id")
            fmt = (report_format or "").strip().lower()
            if fmt not in REPORT_FORMATS:
                raise UserError(f"report_format debe ser uno de: {', '.join(REPORT_FORMATS)}.")
            extra = validate_text(instructions, "instructions", 4000) if instructions else None
            if fmt == "custom" and not extra:
                raise UserError("El formato 'custom' requiere instructions.")
            lang = (language or runtime.settings.default_language).strip()[:12]
            gen = await runtime.state.run(
                runtime.backend.generate_report(nb, fmt, validate_ids(source_ids), lang, extra), timeout_factor=2
            )
            runtime.state.audit.record(
                "generate_report", notebook_id=nb, task_id=gen.task_id, format=fmt, instructions=extra or ""
            )
            return gen.to_dict()

    if runtime.settings.destructive_enabled:

        @mcp.tool(annotations=_DESTRUCTIVE)
        @guard
        async def delete_source(
            notebook_id: NotebookId,
            source_id: SourceId,
            confirm_title: Annotated[
                str,
                Field(
                    description="Título EXACTO actual de la fuente. Obtenlo con list_sources y confírmalo con el usuario."
                ),
            ],
        ) -> dict[str, Any]:
            """Elimina una fuente de forma permanente. Exige repetir el título exacto como confirmación."""
            nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
            current = {s.id: s.title for s in await runtime.state.run(runtime.backend.list_sources(nb))}
            if sid not in current:
                raise UserError("La fuente no existe en este notebook.")
            if confirm_title.strip() != current[sid].strip():
                raise UserError(
                    "confirm_title no coincide con el título actual de la fuente (consúltalo con list_sources)."
                )
            await runtime.state.run(runtime.backend.delete_source(nb, sid))
            runtime.state.cache.invalidate(nb, sid)
            runtime.state.audit.record("delete_source", notebook_id=nb, source_id=sid, title=current[sid])
            return {"deleted": True, "source_id": sid}

        @mcp.tool(annotations=_DESTRUCTIVE)
        @guard
        async def delete_notebook(
            notebook_id: NotebookId,
            confirm_title: Annotated[
                str, Field(description="Título EXACTO actual del notebook. Confírmalo con el usuario.")
            ],
        ) -> dict[str, Any]:
            """Elimina un notebook completo y todo su contenido de forma permanente."""
            nb = validate_id(notebook_id, "notebook_id")
            current = {n.id: n.title for n in await runtime.state.run(runtime.backend.list_notebooks())}
            if nb not in current:
                raise UserError("El notebook no existe.")
            if confirm_title.strip() != current[nb].strip():
                raise UserError(
                    "confirm_title no coincide con el título actual del notebook (consúltalo con list_notebooks)."
                )
            await runtime.state.run(runtime.backend.delete_notebook(nb))
            runtime.state.cache.invalidate(nb)
            runtime.state.audit.record("delete_notebook", notebook_id=nb, title=current[nb])
            return {"deleted": True, "notebook_id": nb}

        @mcp.tool(annotations=_DESTRUCTIVE)
        @guard
        async def delete_note(
            notebook_id: NotebookId,
            note_id: Annotated[str, Field(description="ID de la nota (obtén el ID con list_notes).")],
            confirm_title: Annotated[
                str,
                Field(
                    description="Título EXACTO actual de la nota. Obtenlo con list_notes y confírmalo con el usuario."
                ),
            ],
        ) -> dict[str, Any]:
            """Elimina una nota de forma permanente. Exige repetir el título exacto como confirmación."""
            nb, nid = validate_id(notebook_id, "notebook_id"), validate_id(note_id, "note_id")
            current = {n.id: n.title for n in await runtime.state.run(runtime.backend.list_notes(nb))}
            if nid not in current:
                raise UserError("La nota no existe en este notebook.")
            if confirm_title.strip() != current[nid].strip():
                raise UserError(
                    "confirm_title no coincide con el título actual de la nota (consúltalo con list_notes)."
                )
            await runtime.state.run(runtime.backend.delete_note(nb, nid))
            runtime.state.audit.record("delete_note", notebook_id=nb, note_id=nid, title=current[nid])
            return {"deleted": True, "note_id": nid}

        @mcp.tool(annotations=_DESTRUCTIVE)
        @guard
        async def delete_artifact(
            notebook_id: NotebookId,
            artifact_id: Annotated[
                str, Field(description="ID del artefacto (obtén el ID con list_artifacts).")
            ],
            confirm_title: Annotated[
                str, Field(description="Título EXACTO actual del artefacto. Confírmalo con el usuario.")
            ],
        ) -> dict[str, Any]:
            """Elimina un artefacto generado (informe, audio, cuestionario...) de forma permanente."""
            nb, aid = validate_id(notebook_id, "notebook_id"), validate_id(artifact_id, "artifact_id")
            current = {a.id: a.title for a in await runtime.state.run(runtime.backend.list_artifacts(nb))}
            if aid not in current:
                raise UserError("El artefacto no existe en este notebook.")
            if confirm_title.strip() != current[aid].strip():
                raise UserError(
                    "confirm_title no coincide con el título actual del artefacto (consúltalo con list_artifacts)."
                )
            await runtime.state.run(runtime.backend.delete_artifact(nb, aid))
            runtime.state.audit.record("delete_artifact", notebook_id=nb, artifact_id=aid, title=current[aid])
            return {"deleted": True, "artifact_id": aid}
