"""Generación de artefactos de Studio: audio, vídeo, quiz, tarjetas, mapas, infografías..."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from ..common import _WRITE, NotebookId
from ..errors import guard
from ..models import MindMapInfo
from ..runtime import ServerRuntime
from ..validators import UserError, validate_id, validate_ids, validate_text

_KINDS = (
    "audio",
    "video",
    "quiz",
    "flashcards",
    "mind_map",
    "infographic",
    "slide_deck",
)
_VARIANTS = {
    "audio": ("deep_dive", "brief", "critique", "debate"),
    "video": ("explainer", "brief", "cinematic", "short"),
    "infographic": ("landscape", "portrait", "square"),
    "slide_deck": ("detailed_deck", "presenter_slides"),
}
_QUIZ_KINDS = frozenset({"quiz", "flashcards"})
_LANGUAGE_KINDS = frozenset({"audio", "video", "mind_map", "infographic", "slide_deck"})
_QUANTITIES = ("fewer", "standard", "more")
_DIFFICULTIES = ("easy", "medium", "hard")


def _choice(value: str, label: str, allowed: tuple[str, ...]) -> str | None:
    value = value.strip().lower()
    if not value:
        return None
    if value not in allowed:
        raise UserError(f"{label} debe ser uno de: {', '.join(allowed)}.")
    return value


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    if runtime.settings.writable:

        @mcp.tool(annotations=_WRITE)
        @guard
        async def generate_artifact(
            notebook_id: NotebookId,
            kind: Annotated[
                str,
                Field(description=f"Uno de: {', '.join(_KINDS)}."),
            ],
            source_ids: Annotated[
                list[str] | None, Field(description="Restringe la generación a estas fuentes.")
            ] = None,
            language: Annotated[
                str | None,
                Field(
                    description="Código de idioma (es, en, pt...). Por defecto NLM_DEFAULT_LANGUAGE. "
                    "No aplica a quiz ni flashcards."
                ),
            ] = None,
            instructions: Annotated[
                str | None,
                Field(description="Indicaciones extra para la generación (máx. 4000 caracteres)."),
            ] = None,
            variant: Annotated[
                str | None,
                Field(
                    description="Formato según kind: audio (deep_dive, brief, critique, debate), "
                    "video (explainer, brief, cinematic, short), infographic (landscape, portrait, "
                    "square), slide_deck (detailed_deck, presenter_slides)."
                ),
            ] = None,
            quantity: Annotated[
                str | None, Field(description="Solo quiz y flashcards: fewer, standard, more.")
            ] = None,
            difficulty: Annotated[
                str | None, Field(description="Solo quiz y flashcards: easy, medium, hard.")
            ] = None,
        ) -> dict[str, Any]:
            """Genera un artefacto de Studio: audio, vídeo, quiz, tarjetas, mapa, infografía o presentación.

            Audio, vídeo, quiz, tarjetas, infografía y presentación son **asíncronos**: devuelven
            `task_id`; sigue el estado con `get_generation_status` y localiza el resultado con
            `list_artifacts` (después `read_artifact` o `save_artifact`). `mind_map` es síncrono y queda
            guardado como nota: devuelve `note_id` para leerlo con `read_note`. Las tablas de datos
            existentes se pueden leer y exportar, pero Google ya no permite crear nuevas."""
            nb = validate_id(notebook_id, "notebook_id")
            normalized = (kind or "").strip().lower()
            if normalized not in _KINDS:
                raise UserError(f"kind debe ser uno de: {', '.join(_KINDS)}.")

            raw_variant = (variant or "").strip().lower()
            if raw_variant and normalized not in _VARIANTS:
                raise UserError(f"variant no se aplica a {normalized}.")
            variant_value = _choice(raw_variant, "variant", _VARIANTS.get(normalized, ()))

            raw_quantity = (quantity or "").strip().lower()
            if raw_quantity and normalized not in _QUIZ_KINDS:
                raise UserError("quantity solo se aplica a quiz y flashcards.")
            quantity_value = _choice(raw_quantity, "quantity", _QUANTITIES)

            raw_difficulty = (difficulty or "").strip().lower()
            if raw_difficulty and normalized not in _QUIZ_KINDS:
                raise UserError("difficulty solo se aplica a quiz y flashcards.")
            difficulty_value = _choice(raw_difficulty, "difficulty", _DIFFICULTIES)

            raw_language = (language or "").strip()
            if raw_language and normalized not in _LANGUAGE_KINDS:
                raise UserError("language no se aplica a quiz ni flashcards.")
            lang = (
                (raw_language or runtime.settings.default_language).strip()[:12]
                if normalized in _LANGUAGE_KINDS
                else None
            )
            extra = validate_text(instructions, "instructions", 4000) if instructions else None
            result = await runtime.state.run(
                runtime.backend.generate_artifact(
                    nb,
                    normalized,
                    validate_ids(source_ids),
                    lang,
                    extra,
                    variant_value,
                    quantity_value,
                    difficulty_value,
                ),
                timeout_factor=6 if normalized == "mind_map" else 2,
            )
            audit: dict[str, Any] = {
                "notebook_id": nb,
                "kind": normalized,
                "instructions": extra or "",
            }
            if isinstance(result, MindMapInfo):
                audit["note_id"] = result.note_id
            else:
                audit["task_id"] = result.task_id
            runtime.state.audit.record("generate_artifact", **audit)
            return {"kind": normalized, **result.to_dict()}
