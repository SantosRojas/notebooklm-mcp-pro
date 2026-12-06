# Contribuir

Gracias por ayudar. Este proyecto es un servidor MCP que habla con una API no oficial de NotebookLM;
la prioridad es no romper la seguridad ni el contrato de las herramientas.

## Entorno

```bash
uv sync --extra dev
uv run --extra dev pytest
```

Para el login real hace falta el extra `browser`:

```bash
uv sync --extra browser
uv run notebooklm login
```

## Antes de abrir un PR

```bash
uv run --extra dev ruff check .
uv run --extra dev ruff format --check .
uv run --extra dev mypy
uv run --extra dev pytest
```

El CI ejecuta además `uv build`, `twine check` y un smoke test del wheel. Si tu cambio toca
`backend.py`, añade o ajusta una prueba en `tests/test_adapter.py`; si toca una herramienta, añade una
prueba de servidor en `tests/test_server.py` con el cliente MCP en memoria.

## Reglas de diseño

- **Seguro por defecto:** `readonly`; la escritura y el borrado se habilitan explícitamente y las
  herramientas destructivas no se registran si no están habilitadas.
- **Una frontera:** todo lo que toca `notebooklm-py` vive en `backend.py`. El resto del servidor depende
  del `Protocol Backend`.
- **Rutas contenidas:** resuelve symlinks y `..` antes de comprobar que una ruta está dentro del
  workspace. No añadas escrituras arbitrarias.
- **Sin secretos en logs ni auditoría:** nunca registres contenido, cookies, tokens ni URLs con query.
- **Contenido no confiable:** todo texto que venga de NotebookLM se marca `untrusted_content: true`.
- **Cambios pequeños:** un PR, un tema. No reformatees archivos que no tocas.

## Estilo

- Python 3.10+, `from __future__ import annotations`.
- `ruff format` y `ruff check`; `line-length = 110`.
- Nombres y mensajes de usuario en español, código e identificadores en inglés.
- Los mensajes de error que ve el agente deben ser accionables y no filtrar rutas, cookies ni trazas.

## Reportes de seguridad

No uses issues públicos. Consulta [SECURITY.md](SECURITY.md).
