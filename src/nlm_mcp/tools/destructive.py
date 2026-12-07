"""Borrado permanente: solo si NLM_MCP_ALLOW_DESTRUCTIVE=1."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..common import _DESTRUCTIVE, NotebookId, SourceId
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import UserError, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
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
