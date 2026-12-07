"""Notebooks: listado y metadatos."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..common import _READ, NotebookId
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import clamp, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def list_notebooks(
        query: Annotated[
            str | None, Field(description="Filtra por texto en el título (sin mayúsculas).")
        ] = None,
        limit: Annotated[int, Field(description="Máximo de resultados (1-200).")] = 50,
    ) -> dict[str, Any]:
        """Lista los notebooks de la cuenta (id, título, nº de fuentes, fechas)."""
        items = await runtime.state.run(runtime.backend.list_notebooks())
        if query:
            q = query.strip().lower()
            items = [n for n in items if q in n.title.lower()]
        limit = clamp(limit, 1, 200)
        return {
            "count": len(items[:limit]),
            "total": len(items),
            "notebooks": [n.to_dict() for n in items[:limit]],
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def get_notebook(notebook_id: NotebookId) -> dict[str, Any]:
        """Metadatos de un notebook, su resumen generado y temas sugeridos."""
        nb = validate_id(notebook_id, "notebook_id")
        overview = await runtime.state.run(runtime.backend.get_overview(nb))
        out = overview.notebook.to_dict()
        out.update(
            summary=overview.summary,
            suggested_topics=overview.suggested_topics,
            sources_cached_locally=len(runtime.state.cache.cached_ids(nb)),
        )
        return out
