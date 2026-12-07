"""Recursos MCP: notebooks y Markdown de una fuente."""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from ..errors import guard_resource
from ..runtime import ServerRuntime
from ..validators import validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.resource(
        "notebooklm://notebooks",
        name="notebooks",
        mime_type="application/json",
        description="Lista de notebooks de la cuenta.",
    )
    @guard_resource
    async def notebooks_resource() -> str:
        items = await runtime.state.run(runtime.backend.list_notebooks())
        return json.dumps([n.to_dict() for n in items], ensure_ascii=False, indent=2)

    @mcp.resource(
        "notebooklm://notebooks/{notebook_id}/sources/{source_id}",
        name="source_markdown",
        mime_type="text/markdown",
        description="Contenido Markdown de una fuente (hasta 200 000 caracteres).",
    )
    @guard_resource
    async def source_resource(notebook_id: str, source_id: str) -> str:
        nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
        item, _ = await runtime.state.fetch_markdown(nb, sid)
        limit = 200_000
        if len(item.content) > limit:
            return (
                item.content[:limit]
                + f"\n\n[… truncado: {len(item.content)} caracteres en total; usa la herramienta read_source]"
            )
        return item.content
