"""Chat con citas e historial de conversación."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from .. import mdtools
from ..answerfmt import split_suggestions
from ..common import _READ, _WRITE, NotebookId
from ..errors import guard
from ..runtime import ServerRuntime
from ..validators import (
    clamp,
    validate_conversation_id,
    validate_id,
    validate_ids,
    validate_text,
)


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_WRITE)
    @guard
    async def ask_notebook(
        notebook_id: NotebookId,
        question: Annotated[
            str, Field(description="Pregunta; NotebookLM responde solo con base en las fuentes.")
        ],
        source_ids: Annotated[
            list[str] | None, Field(description="Restringe la respuesta a estas fuentes.")
        ] = None,
        conversation_id: Annotated[
            str | None, Field(description="ID devuelto antes, para repreguntar con contexto.")
        ] = None,
    ) -> dict[str, Any]:
        """Pregunta al notebook y devuelve respuesta con citas a fuentes. Consume cuota de chat y queda en el historial del notebook."""
        nb = validate_id(notebook_id, "notebook_id")
        q = validate_text(question, "question", 4000)
        conv = validate_conversation_id(conversation_id) if conversation_id else None
        result = await runtime.state.run(
            runtime.backend.ask(nb, q, validate_ids(source_ids), conv), timeout_factor=3
        )
        names = await runtime.titles(nb)
        answer, suggestions = split_suggestions(result.answer)
        payload: dict[str, Any] = {
            "answer": answer,
            "conversation_id": result.conversation_id,
            "turn_number": result.turn_number,
            "citations": [
                {
                    "n": c.citation_number,
                    "source_id": c.source_id,
                    "source_title": names.get(c.source_id),
                    "cited_text": mdtools.snippet(c.cited_text or "", 800) or None,
                }
                for c in result.citations
            ],
            "untrusted_content": True,
        }
        if suggestions:
            # Oferta conversacional de NotebookLM (Studio/flashcards): no es la respuesta,
            # pero tampoco se descarta — va a su propio campo.
            payload["suggestions"] = suggestions
        return payload

    @mcp.tool(annotations=_READ)
    @guard
    async def get_chat_history(
        notebook_id: NotebookId,
        limit: Annotated[int, Field(description="Máximo de turnos a recuperar (1-50).")] = 20,
    ) -> dict[str, Any]:
        """Historial de chat del notebook: turnos (pregunta, respuesta) más recientes.

        Los turnos vienen recortados y sin conversation_id: para repreguntar con contexto, usa el
        que devolvió ask_notebook."""
        nb = validate_id(notebook_id, "notebook_id")
        turns = await runtime.state.run(
            runtime.backend.get_chat_history(nb, clamp(limit, 1, 50)), timeout_factor=2
        )
        return {
            "notebook_id": nb,
            "count": len(turns),
            "turns": [
                {"question": mdtools.snippet(t.question, 1000), "answer": mdtools.snippet(t.answer, 2000)}
                for t in turns
            ],
            "untrusted_content": True,
        }
