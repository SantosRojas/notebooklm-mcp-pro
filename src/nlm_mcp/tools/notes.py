"""Notas: listado y lectura paginada."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import mdtools
from ..common import _READ, NotebookId, page_size
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def list_notes(notebook_id: NotebookId) -> dict[str, Any]:
        """Lista las notas del notebook con una vista previa."""
        nb = validate_id(notebook_id, "notebook_id")
        notes = await runtime.state.run(runtime.backend.list_notes(nb))
        return {
            "count": len(notes),
            "notes": [
                {
                    "id": n.id,
                    "title": n.title,
                    "created_at": n.created_at,
                    "preview": mdtools.snippet(n.content, 200),
                }
                for n in notes
            ],
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def read_note(
        notebook_id: NotebookId,
        note_id: Annotated[str, Field(description="ID de la nota (obtenla con list_notes).")],
        offset: Annotated[int, Field(description="Posición (caracteres) desde la que leer.")] = 0,
        max_chars: Annotated[
            int | None, Field(description="Tamaño de página. Por defecto y máximo: NLM_MAX_CHARS.")
        ] = None,
    ) -> dict[str, Any]:
        """Lee una nota completa (paginada)."""
        nb, nid = validate_id(notebook_id, "notebook_id"), validate_id(note_id, "note_id")
        note = await runtime.state.run(runtime.backend.get_note(nb, nid))
        return {
            "id": note.id,
            "title": note.title,
            **mdtools.paginate(note.content, offset, page_size(runtime.settings, max_chars)),
            "untrusted_content": True,
        }
