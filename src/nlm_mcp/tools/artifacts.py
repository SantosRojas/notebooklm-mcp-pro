"""Artefactos: listado, lectura de adjuntos e informes."""

from __future__ import annotations

import base64
import json
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.types import (
    AudioContent,
    BlobResourceContents,
    CallToolResult,
    ContentBlock,
    EmbeddedResource,
    ImageContent,
    TextContent,
)
from pydantic import Field

from .. import mdtools
from ..backend import (
    ARTIFACT_BINARY_TYPES,
    ARTIFACT_READ_FORMATS,
    DEFAULT_ARTIFACT_MAX_BYTES,
    MAX_ARTIFACT_MAX_BYTES,
)
from ..common import _READ, NotebookId, page_size
from ..errors import ArtifactSizeLimitError, guard, is_artifact_not_ready
from ..runtime import ServerRuntime
from ..validators import UserError, validate_id


def register(mcp: MCPServer, runtime: ServerRuntime) -> None:
    @mcp.tool(annotations=_READ)
    @guard
    async def list_artifacts(notebook_id: NotebookId) -> dict[str, Any]:
        """Lista los artefactos generados (informes, audio, cuestionarios, mapas mentales...) y su estado."""
        nb = validate_id(notebook_id, "notebook_id")
        items = await runtime.state.run(runtime.backend.list_artifacts(nb))
        return {"count": len(items), "artifacts": [a.to_dict() for a in items], "untrusted_content": True}

    @mcp.tool(annotations=_READ)
    @guard
    async def read_artifact(
        notebook_id: NotebookId,
        artifact_id: Annotated[str, Field(description="ID del artefacto (obtenlo con list_artifacts).")],
        offset: Annotated[int, Field(description="Posición (caracteres) desde la que leer.")] = 0,
        max_chars: Annotated[
            int | None, Field(description="Tamaño de página. Por defecto y máximo: NLM_MAX_CHARS.")
        ] = None,
        max_bytes: Annotated[
            int | None,
            Field(
                description="Límite para adjuntos binarios. Por defecto 20 MiB; máximo 50 MiB.",
                ge=1,
                le=MAX_ARTIFACT_MAX_BYTES,
            ),
        ] = None,
    ) -> CallToolResult:
        """Lee artefactos textuales o adjunta audio, vídeo, infografías y presentaciones generados en Studio."""
        nb, aid = validate_id(notebook_id, "notebook_id"), validate_id(artifact_id, "artifact_id")
        items = await runtime.state.run(runtime.backend.list_artifacts(nb))
        artifact = next((item for item in items if item.id == aid), None)
        if artifact is None:
            raise UserError("El artefacto no existe en este notebook (consúltalo con list_artifacts).")
        artifact_type = artifact.type.casefold()
        output_format = ARTIFACT_READ_FORMATS.get(artifact_type)
        if output_format is None:
            raise UserError(
                f"El artefacto {aid} es de tipo «{artifact.type}» y no tiene una representación compatible "
                "con read_artifact. Se admiten report, quiz, flashcards, mind_map, data_table, audio, video, "
                "infographic y slide_deck."
            )
        is_binary = artifact_type in ARTIFACT_BINARY_TYPES
        if is_binary and (offset != 0 or max_chars is not None):
            raise UserError("offset y max_chars solo se aplican a artefactos textuales.")
        if not is_binary and max_bytes is not None:
            raise UserError("max_bytes solo se aplica a audio, vídeo, infografías y presentaciones.")
        byte_limit = (max_bytes or DEFAULT_ARTIFACT_MAX_BYTES) if is_binary else None
        try:
            content = await runtime.state.run(
                runtime.backend.read_artifact(nb, aid, artifact.type, byte_limit),
                timeout_factor=2,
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
        if is_binary:
            size_bytes = len(content.data)
            if byte_limit is not None and size_bytes > byte_limit:
                raise UserError(
                    f"El artefacto pesa {size_bytes} bytes y supera el límite de {byte_limit} bytes. "
                    f"Reintenta con max_bytes (máximo {MAX_ARTIFACT_MAX_BYTES} bytes)."
                )
            encoded = base64.b64encode(content.data).decode("ascii")
            metadata = {
                "artifact_id": aid,
                "title": artifact.title,
                "type": artifact.type,
                "format": content.format,
                "mime_type": content.mime_type,
                "size_bytes": size_bytes,
                "untrusted_content": True,
            }
            if artifact_type == "audio":
                attachment: ContentBlock = AudioContent(data=encoded, mime_type=content.mime_type)
            elif artifact_type == "infographic":
                attachment = ImageContent(data=encoded, mime_type=content.mime_type)
            else:
                attachment = EmbeddedResource(
                    resource=BlobResourceContents(
                        uri=f"notebooklm://notebooks/{nb}/artifacts/{aid}/{content.format}",
                        mime_type=content.mime_type,
                        blob=encoded,
                    )
                )
            return CallToolResult(
                content=[
                    TextContent(text=json.dumps(metadata, ensure_ascii=False)),
                    attachment,
                ],
                structured_content=metadata,
            )

        text = content.data.decode("utf-8", errors="replace")
        result = {
            "artifact_id": aid,
            "title": artifact.title,
            "type": artifact.type,
            "format": output_format,
            **mdtools.paginate(text, offset, page_size(runtime.settings, max_chars)),
            "untrusted_content": True,
        }
        return CallToolResult(
            content=[TextContent(text=json.dumps(result, ensure_ascii=False))],
            structured_content=result,
        )

    @mcp.tool(annotations=_READ)
    @guard
    async def read_report(
        notebook_id: NotebookId,
        artifact_id: Annotated[
            str, Field(description="ID del artefacto (obtenlo con list_artifacts); debe ser de tipo report.")
        ],
        offset: Annotated[int, Field(description="Posición (caracteres) desde la que leer.")] = 0,
        max_chars: Annotated[
            int | None, Field(description="Tamaño de página. Por defecto y máximo: NLM_MAX_CHARS.")
        ] = None,
    ) -> dict[str, Any]:
        """Lee en Markdown un informe (briefing, guía de estudio...), paginado.

        Solo los **informes** (tipo `report`, los que crea `generate_report`): un archivo subido, un
        audio o una presentación no tienen texto que leer y la llamada lo dirá con el tipo que tiene
        en lugar del «no está listo» interno de NotebookLM."""
        nb, aid = validate_id(notebook_id, "notebook_id"), validate_id(artifact_id, "artifact_id")
        try:
            text = await runtime.state.run(runtime.backend.read_report(nb, aid), timeout_factor=2)
        except Exception as exc:  # noqa: BLE001 - se re-lanza siempre; solo se enriquece el mensaje
            if not is_artifact_not_ready(exc):
                raise
            tipo = await runtime.artifact_type(nb, aid)
            if tipo == "report":
                raise UserError(
                    f"El informe {aid} todavía no se puede descargar ({type(exc).__name__}). Sigue su "
                    "estado con get_generation_status y reintenta cuando termine."
                ) from None
            if tipo:
                raise UserError(
                    f"El artefacto {aid} no es un informe (tipo «{tipo}»): read_report solo descarga los "
                    "informes que crea generate_report. Para el texto de las fuentes usa read_source o "
                    "export_markdown; para las notas, read_note."
                ) from None
            raise
        return {
            "artifact_id": aid,
            **mdtools.paginate(text, offset, page_size(runtime.settings, max_chars)),
            "untrusted_content": True,
        }
