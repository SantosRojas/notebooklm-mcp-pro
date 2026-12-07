"""Fuentes: listado y lectura paginada de Markdown."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import mdtools
from ..common import _READ, NotebookId, SourceId, page_size
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import clamp, validate_id, validate_text


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def list_sources(
        notebook_id: NotebookId,
        source_type: Annotated[
            str | None,
            Field(
                description="Filtra por tipo: pdf, markdown, web_page, youtube, pasted_text, docx, google_docs..."
            ),
        ] = None,
        status: Annotated[
            str | None, Field(description="Filtra por estado: ready, processing, error.")
        ] = None,
        limit: Annotated[
            int | None, Field(description="Máximo de fuentes a devolver (1-100). Por defecto, todas.")
        ] = None,
    ) -> dict[str, Any]:
        """Lista las fuentes de un notebook con tipo, estado, URL y nº de palabras."""
        nb = validate_id(notebook_id, "notebook_id")
        items = await runtime.state.run(runtime.backend.list_sources(nb))
        if source_type:
            items = [s for s in items if s.type == source_type.strip().lower()]
        if status:
            items = [s for s in items if s.status == status.strip().lower()]
        returned = items if limit is None else items[: clamp(limit, 1, 100)]
        return {
            "notebook_id": nb,
            "count": len(returned),
            "total": len(items),
            "sources": [s.to_dict() for s in returned],
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def read_source(
        notebook_id: NotebookId,
        source_id: SourceId,
        offset: Annotated[
            int,
            Field(
                description="Posición (caracteres) desde la que leer; usa next_offset de la página anterior."
            ),
        ] = 0,
        max_chars: Annotated[
            int | None, Field(description="Tamaño de página. Por defecto y máximo: NLM_MAX_CHARS.")
        ] = None,
        refresh: Annotated[
            bool, Field(description="Ignora la caché y vuelve a descargar la fuente.")
        ] = False,
    ) -> dict[str, Any]:
        """Lee una fuente en Markdown, paginada. Para documentos largos prefiere get_source_outline + read_source_section."""
        nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
        item, age = await runtime.state.fetch_markdown(nb, sid, force=refresh)
        page = mdtools.paginate(item.content, offset, page_size(runtime.settings, max_chars))
        return {
            "source_id": sid,
            "title": item.title,
            "url": item.url,
            "cache_age_seconds": round(age),
            **page,
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def get_source_outline(notebook_id: NotebookId, source_id: SourceId) -> dict[str, Any]:
        """Índice de encabezados (nivel, título, línea, posición) de una fuente en Markdown."""
        nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
        item, _ = await runtime.state.fetch_markdown(nb, sid)
        heads = mdtools.outline(item.content)
        return {
            "source_id": sid,
            "title": item.title,
            "total_chars": len(item.content),
            "headings": [h.to_dict() for h in heads],
            "note": None if heads else "Sin encabezados Markdown: usa read_source con offset.",
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def read_source_section(
        notebook_id: NotebookId,
        source_id: SourceId,
        heading: Annotated[
            str,
            Field(description="Título del encabezado (exacto o fragmento único). Ver get_source_outline."),
        ],
        occurrence: Annotated[
            int, Field(description="Si el título se repite, cuál de ellos (1 = primero).")
        ] = 1,
        offset: Annotated[
            int, Field(description="Posición (caracteres) desde la que leer dentro de la sección.")
        ] = 0,
        max_chars: Annotated[
            int | None, Field(description="Tamaño de página. Por defecto y máximo: NLM_MAX_CHARS.")
        ] = None,
    ) -> dict[str, Any]:
        """Lee solo una sección (hasta el siguiente encabezado del mismo nivel o superior)."""
        nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
        item, _ = await runtime.state.fetch_markdown(nb, sid)
        section, head = mdtools.extract_section(
            item.content, validate_text(heading, "heading", 300), occurrence
        )
        page = mdtools.paginate(section, offset, page_size(runtime.settings, max_chars))
        return {
            "source_id": sid,
            "title": item.title,
            "heading": head.title,
            "level": head.level,
            "line": head.line,
            **page,
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_READ)
    @guard
    async def get_source_guide(notebook_id: NotebookId, source_id: SourceId) -> dict[str, Any]:
        """Resumen y palabras clave que NotebookLM genera para una fuente."""
        nb, sid = validate_id(notebook_id, "notebook_id"), validate_id(source_id, "source_id")
        guide = await runtime.state.run(runtime.backend.get_source_guide(nb, sid))
        return {"source_id": sid, **guide.to_dict(), "untrusted_content": True}
