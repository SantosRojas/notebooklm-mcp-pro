"""Contrato de entrada de las tools: rechazar los argumentos desconocidos.

El SDK deriva el modelo Pydantic de argumentos de cada tool a partir de su firma, con la
configuración por defecto de Pydantic (``extra="ignore"``): un nombre mal escrito (``limit``
en vez de ``max_matches``) se descarta **en silencio** y la tool se ejecuta con sus valores por
defecto. Para un servidor que consumen agentes eso convierte un error de tecleo en un resultado
distinto sin aviso, así que pedimos ``extra="forbid"``: Pydantic rechaza el campo y el SDK
devuelve un error que lo nombra. El esquema publicado hereda el cambio
(``"additionalProperties": false``), de modo que quien llama ve la restricción de antemano.

Se aplica sobre ``ArgModelBase``, la base de la que el SDK deriva el modelo de cada tool, y
siempre antes de registrar ninguna (lo hace ``build_server``). Después se comprueba con el
propio constructor del SDK que la restricción surte efecto: si una versión futura de ``mcp``
deja de heredar esa configuración, se revierte y ``health_check`` informa ``false`` en vez de
mentir. ``tests/test_server.py`` detecta la regresión porque exige que la llamada falle.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from pydantic import ConfigDict, ValidationError

log = logging.getLogger("nlm_mcp")


def _probe_strict(func_metadata: Callable[..., Any]) -> bool:
    """Construye un modelo con el SDK y verifica que rechaza un campo no declarado."""

    def _probe(value: int = 0) -> None:
        return None

    try:
        model = func_metadata(_probe).arg_model
    except Exception:  # noqa: BLE001 - si el SDK cambió, no hay garantía: se revierte
        return False
    try:
        model.model_validate({"value": 1, "unexpected": 2})
    except ValidationError:
        return True
    except Exception:  # noqa: BLE001 - un fallo distinto no demuestra que sea estricto
        return False
    return False


def apply_strict_arguments() -> bool:
    """Exige que las tools rechacen los argumentos que no declaran.

    Devuelve si se pudo aplicar (``False`` = el SDK no expone dónde hacerlo, o dejó de
    heredar la configuración, y se mantiene el comportamiento permisivo por defecto).
    Es idempotente.
    """
    try:
        from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase, func_metadata
    except ImportError:  # pragma: no cover - depende de la versión de mcp
        log.warning("mcp no expone ArgModelBase: los argumentos desconocidos se ignorarán en silencio")
        return False
    original = ArgModelBase.model_config
    config: ConfigDict = {**original, "extra": "forbid"}
    ArgModelBase.model_config = config
    if _probe_strict(func_metadata):
        return True
    ArgModelBase.model_config = original
    log.warning("mcp no aplicó extra='forbid': los argumentos desconocidos se ignorarán en silencio")
    return False
