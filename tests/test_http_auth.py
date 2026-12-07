"""Tests del transporte HTTP autenticado: CLI, cableado en el servidor y respuesta real.

La parte unitaria del verificador está en `test_auth.py`.
"""

from __future__ import annotations

from unittest.mock import patch

from starlette.testclient import TestClient

from nlm_mcp.auth import build_auth, build_transport_security
from nlm_mcp.config import Settings
from nlm_mcp.server import build_server

TOKEN = "mi-token-secreto-123456"


def _settings(tmp_path, **extra) -> Settings:
    env = {
        "NLM_CACHE_DIR": str(tmp_path),
        "NLM_WORKSPACE": str(tmp_path),
        **extra,
    }
    return Settings.from_env(env)


# ── CLI ──


def test_cli_reads_token_from_custom_env_var(monkeypatch, tmp_path):
    """--auth-token-env lee el token de otra variable y lo usa al construir el servidor."""
    monkeypatch.setenv("NLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NLM_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("MI_TOKEN_PERSONALIZADO", TOKEN)
    monkeypatch.delenv("NLM_MCP_AUTH_TOKEN", raising=False)

    from nlm_mcp.__main__ import main

    with patch("nlm_mcp.__main__.build_server") as mock_build_server:
        mock_build_server.return_value.run = lambda *a, **kw: None
        exit_code = main(
            [
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--allow-remote",
                "--auth-token-env",
                "MI_TOKEN_PERSONALIZADO",
                "--env-file",
                "/nonexistent",
            ]
        )

    assert exit_code == 0
    # El verifier recibido debe validar el token de la variable personalizada.
    verifier = mock_build_server.call_args.kwargs["token_verifier"]
    assert verifier is not None
    assert verifier.token == TOKEN


def test_cli_remote_without_token_and_without_insecure_fails(monkeypatch, tmp_path, capsys):
    """HTTP remoto sin token y sin --insecure-no-auth falla con mensaje accionable."""
    monkeypatch.setenv("NLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NLM_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("NLM_MCP_AUTH_TOKEN", raising=False)

    from nlm_mcp.__main__ import main

    exit_code = main(
        [
            "--transport",
            "streamable-http",
            "--host",
            "0.0.0.0",
            "--allow-remote",
            "--env-file",
            "/nonexistent",
        ]
    )
    assert exit_code == 2
    err = capsys.readouterr().err
    assert "autenticación" in err.lower()
    assert "--insecure-no-auth" in err
    assert "NLM_MCP_AUTH_TOKEN" in err


def test_cli_remote_with_insecure_no_auth_succeeds_with_warning(monkeypatch, tmp_path, caplog):
    """Con --insecure-no-auth se arranca sin token, pero con aviso explícito."""
    monkeypatch.setenv("NLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NLM_WORKSPACE", str(tmp_path))
    monkeypatch.delenv("NLM_MCP_AUTH_TOKEN", raising=False)

    from nlm_mcp.__main__ import main

    with patch("nlm_mcp.__main__.build_server") as mock_build_server:
        mock_build_server.return_value.run = lambda *a, **kw: None
        exit_code = main(
            [
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--allow-remote",
                "--insecure-no-auth",
                "--env-file",
                "/nonexistent",
            ]
        )

    assert exit_code == 0
    assert any("INSECURITY WARNING" in record.message for record in caplog.records)
    # Sin token no debe pasar verifier ni auth al servidor.
    assert mock_build_server.call_args.kwargs["token_verifier"] is None
    assert mock_build_server.call_args.kwargs["auth"] is None


def test_cli_remote_with_token_passes_auth_to_server(monkeypatch, tmp_path):
    """Con token configurado, el servidor se construye con verifier y auth."""
    monkeypatch.setenv("NLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NLM_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("NLM_MCP_AUTH_TOKEN", TOKEN)

    from nlm_mcp.__main__ import main

    with patch("nlm_mcp.__main__.build_server") as mock_build_server:
        mock_build_server.return_value.run = lambda *a, **kw: None
        exit_code = main(
            [
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--allow-remote",
                "--env-file",
                "/nonexistent",
            ]
        )

    assert exit_code == 0
    kwargs = mock_build_server.call_args.kwargs
    assert kwargs["token_verifier"] is not None
    assert kwargs["auth"] is not None
    assert str(kwargs["auth"].resource_server_url) == "http://localhost:8765/"


def test_cli_warns_when_binding_wildcard_without_allowed_hosts(monkeypatch, tmp_path, capsys):
    """Escuchar en 0.0.0.0 sin declarar hosts avisa: si no, las peticiones remote dan 421."""
    monkeypatch.setenv("NLM_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("NLM_WORKSPACE", str(tmp_path))
    monkeypatch.setenv("NLM_MCP_AUTH_TOKEN", TOKEN)
    monkeypatch.delenv("NLM_MCP_ALLOWED_HOSTS", raising=False)

    from nlm_mcp.__main__ import main

    with patch("nlm_mcp.__main__.build_server") as mock_build_server:
        mock_build_server.return_value.run = lambda *a, **kw: None
        main(
            [
                "--transport",
                "streamable-http",
                "--host",
                "0.0.0.0",
                "--allow-remote",
                "--env-file",
                "/nonexistent",
            ]
        )

    err = capsys.readouterr().err
    assert "NLM_MCP_ALLOWED_HOSTS" in err


# ── Cableado en el servidor ──


def test_build_server_wires_token_verifier_and_auth(tmp_path, backend):
    """build_server pasa el verifier y los auth settings al MCPServer."""
    settings = _settings(tmp_path, NLM_MCP_AUTH_TOKEN=TOKEN)
    verifier, auth_settings = build_auth(settings, host="127.0.0.1", port=8765)
    assert verifier is not None and auth_settings is not None

    server = build_server(settings, backend, token_verifier=verifier, auth=auth_settings)
    assert server.settings.auth is not None
    assert server._token_verifier is verifier


def test_build_server_without_auth_has_no_token_verifier(tmp_path, backend):
    """Sin token no se pasa auth: el SDK lo rechazaría (auth exige verifier y viceversa)."""
    server = build_server(_settings(tmp_path), backend)
    assert server.settings.auth is None
    assert server._token_verifier is None


# ── Transporte HTTP real ──


def test_http_transport_requires_bearer_token(tmp_path, backend):
    """Prueba funcional: sin cabecera Authorization responde 401; con el token, 200."""
    settings = _settings(tmp_path, NLM_MCP_AUTH_TOKEN=TOKEN)
    verifier, auth_settings = build_auth(settings, host="127.0.0.1", port=8765)
    assert verifier is not None and auth_settings is not None
    server = build_server(settings, backend, token_verifier=verifier, auth=auth_settings)
    app = server.streamable_http_app(
        transport_security=build_transport_security(settings, host="127.0.0.1", port=8765)
    )

    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        sin_token = client.post("/mcp", headers=headers, json=init)
        assert sin_token.status_code == 401

        token_incorrecto = client.post(
            "/mcp", headers={**headers, "Authorization": "Bearer token-incorrecto"}, json=init
        )
        assert token_incorrecto.status_code == 401

        con_token = client.post("/mcp", headers={**headers, "Authorization": f"Bearer {TOKEN}"}, json=init)
        assert con_token.status_code == 200
