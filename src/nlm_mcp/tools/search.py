"""Búsqueda: semántica de NotebookLM, BM25 local y grep sobre la caché."""

from __future__ import annotations

import re
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import mdtools
from ..common import _LOCAL_WRITE, _READ, _REGEX_SCAN_BUDGET_SECONDS, NotebookId
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import clamp, validate_id, validate_ids, validate_regex, validate_text


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def search_sources(
        notebook_id: NotebookId,
        query: Annotated[str, Field(description="Consulta en lenguaje natural.")],
        source_ids: Annotated[
            list[str] | None, Field(description="Limita la búsqueda a estas fuentes.")
        ] = None,
        limit: Annotated[int, Field(description="Máximo de fragmentos (1-30).")] = 10,
    ) -> dict[str, Any]:
        """Búsqueda semántica de NotebookLM: fragmentos más relevantes ordenados por relevancia."""
        nb = validate_id(notebook_id, "notebook_id")
        q = validate_text(query, "query")
        hits = await runtime.state.run(
            runtime.backend.search(nb, q, validate_ids(source_ids), clamp(limit, 1, 30))
        )
        names = await runtime.titles(nb)
        return {
            "query": q,
            "count": len(hits),
            "results": [
                {
                    "source_id": h.source_id,
                    "source_title": names.get(h.source_id),
                    "rank": h.rank,
                    "text": mdtools.snippet(h.text, 1500),
                }
                for h in hits
            ],
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def keyword_search(
        query: Annotated[
            str, Field(description="Palabras clave (se ignoran tildes, mayúsculas y palabras vacías).")
        ],
        notebook_id: Annotated[
            str | None, Field(description="Notebook concreto. Omitir = barre todas las de la cuenta.")
        ] = None,
        notebook_ids: Annotated[
            list[str] | None,
            Field(description="Limita el barrido a estas notebooks (solo si omites notebook_id)."),
        ] = None,
        source_ids: Annotated[
            list[str] | None, Field(description="Limita la búsqueda a estas fuentes (requiere notebook_id).")
        ] = None,
        limit: Annotated[int, Field(description="Máximo total de fragmentos devueltos (1-50).")] = 15,
        max_notebooks: Annotated[int, Field(description="Tope de notebooks a escanear (1-50).")] = 20,
        auto_sync: Annotated[
            bool,
            Field(description="Descarga a la caché las fuentes que falten (la primera vez puede tardar)."),
        ] = True,
    ) -> dict[str, Any]:
        """Búsqueda léxica BM25 local (sin cuota) en un notebook o en todas a la vez.

        Sin `notebook_id` barre todas las notebooks (o `notebook_ids`) y etiqueta cada resultado con
        su notebook de origen: sirve para saber en cuál documentaste algo sin recorrerlas una por una.
        `notebooks_scanned_ids` dice cuáles se recorrieron de verdad (con `max_notebooks` puede que la
        que te interesa se quedara fuera). Una notebook con problemas no aborta el barrido
        (`notebook_errors` con `ref`)."""
        q = validate_text(query, "query")
        runtime.scope_ids(source_ids, notebook_id)
        tope = clamp(limit, 1, 50)
        targets = await runtime.targets(notebook_id, notebook_ids, max_notebooks)

        def scan(nb: str, ready: list[Any], _deadline: float | None) -> tuple[list[dict[str, Any]], int]:
            index, searched = runtime.state.bm25_for(nb, ready)
            return index.search(q, tope), searched

        encontrados, metricas = await runtime.sweep(
            targets, source_ids, auto_sync, scan, tool="keyword_search"
        )
        results = sorted(encontrados, key=lambda r: r["score"], reverse=True)[:tope]
        return {
            "query": q,
            **metricas,
            "count": len(results),
            "results": results,
            "untrusted_content": True,
        }

    @mcp.tool(annotations=_LOCAL_WRITE)
    @guard
    async def grep(
        pattern: Annotated[str, Field(description="Texto a buscar (literal por defecto).")],
        notebook_id: Annotated[
            str | None, Field(description="Notebook concreto. Omitir = busca en todas las de la cuenta.")
        ] = None,
        notebook_ids: Annotated[
            list[str] | None,
            Field(description="Limita el barrido a estas notebooks (solo si omites notebook_id)."),
        ] = None,
        literal: Annotated[
            bool, Field(description="true = texto literal; false = expresión regular de Python.")
        ] = True,
        case_sensitive: Annotated[
            bool, Field(description="Distingue mayúsculas/minúsculas (por defecto, no).")
        ] = False,
        source_ids: Annotated[
            list[str] | None, Field(description="Limita la búsqueda a estas fuentes (requiere notebook_id).")
        ] = None,
        context_lines: Annotated[int, Field(description="Líneas de contexto antes/después (0-10).")] = 2,
        max_matches: Annotated[int, Field(description="Máximo total de coincidencias (1-200).")] = 50,
        max_notebooks: Annotated[int, Field(description="Tope de notebooks a recorrer (1-50).")] = 20,
        auto_sync: Annotated[
            bool,
            Field(description="Descarga a la caché las fuentes que falten (la primera vez puede tardar)."),
        ] = True,
    ) -> dict[str, Any]:
        """Busca un texto o regex (como grep) en la caché: en un notebook o en todas a la vez.

        Devuelve línea + contexto. Sin `notebook_id` recorre todas las notebooks de la cuenta y
        etiqueta cada coincidencia con su origen (`notebooks_scanned_ids` dice cuáles se recorrieron);
        una notebook con problemas no aborta el barrido (`notebook_errors` con `ref`). Es literal salvo
        que uses `literal=false`."""
        raw = validate_text(pattern, "pattern", 300)
        regex = validate_regex(re.escape(raw) if literal else raw, case_sensitive=case_sensitive)
        runtime.scope_ids(source_ids, notebook_id)
        targets = await runtime.targets(notebook_id, notebook_ids, max_notebooks)
        budget, ctx = clamp(max_matches, 1, 200), clamp(context_lines, 0, 10)

        # Con regex propia se presupuesta el escaneo para que un patrón patológico no cuelgue la tool.
        def scan(nb: str, ready: list[Any], deadline: float | None) -> tuple[list[dict[str, Any]], int]:
            encontrados: list[dict[str, Any]] = []
            for s in ready:
                if len(encontrados) > budget:  # esta notebook ya aportó de sobra
                    break
                item = runtime.state.cache.get(nb, s.id, allow_stale=True)
                if item is None:
                    continue
                # Se pide una coincidencia de más por fuente para saber si quedó algo sin listar.
                found = mdtools.grep(
                    item.content, regex, ctx, max(1, budget + 1 - len(encontrados)), deadline
                )
                encontrados.extend({"source_id": s.id, "source_title": s.title, **m} for m in found)
            return encontrados, len(ready)

        encontrados, metricas = await runtime.sweep(
            targets,
            source_ids,
            auto_sync,
            scan,
            tool="grep",
            scan_timeout=_REGEX_SCAN_BUDGET_SECONDS if not literal else None,
        )
        timed_out_notebooks = metricas.get("timed_out_notebooks", [])
        return {
            "pattern": raw,
            "literal": literal,
            "case_sensitive": case_sensitive,
            **metricas,
            "count": min(len(encontrados), budget),
            "truncated": len(encontrados) > budget,
            "timed_out": bool(timed_out_notebooks) or None,
            "timed_out_notebooks": timed_out_notebooks,
            "matches": encontrados[:budget],
            "untrusted_content": True,
        }
