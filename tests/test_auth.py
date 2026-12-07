"""Tests del módulo de autenticación Bearer estático (verificador, config, DNS rebinding).

La parte que toca el CLI y el transporte HTTP real está en `test_http_auth.py`.
"""

from __future__ import annotations

import hmac
from unittest.mock import patch

import pytest
from pydantic import AnyHttpUrl

from nlm_mcp.auth import StaticTokenVerifier, build_auth, build_transport_security
from nlm_mcp.config import Settings

TOKEN = "mi-token-secreto-123456"

# ── StaticTokenVerifier ──


async def test_verifier_correct_token_returns_access_token():
    """Token correcto devuelve AccessToken con los campos esperados."""
    verifier = StaticTokenVerifier(TOKEN, resource=AnyHttpUrl("http://localhost:8765/"))
    token = await verifier.verify_token(TOKEN)

    assert token is not None
    assert token.token == TOKEN
    assert token.scopes == ["notebooklm"]
    assert token.client_id == "static"
    assert token.resource is not None
    assert str(token.resource) == "http://localhost:8765/"


async def test_verifier_incorrect_token_returns_none():
    """Token incorrecto devuelve None (el SDK responde 401)."""
    verifier = StaticTokenVerifier(TOKEN)
    assert await verifier.verify_token("token-incorrecto") is None


async def test_verifier_empty_token_returns_none():
    """Token vacío devuelve None."""
    verifier = StaticTokenVerifier(TOKEN)
    assert await verifier.verify_token("") is None


async def test_verifier_none_token_returns_none():
    """None como token devuelve None."""
    verifier = StaticTokenVerifier(TOKEN)
    assert await verifier.verify_token(None) is None  # type: ignore[arg-type]


async def test_verifier_uses_hmac_compare_digest():
    """La comparación del token pasa por hmac.compare_digest (tiempo constante)."""
    calls: list[tuple[bytes, bytes]] = []
    original = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return original(a, b)

    with patch("hmac.compare_digest", side_effect=spy):
        verifier = StaticTokenVerifier(TOKEN)
        await verifier.verify_token(TOKEN)

    assert calls == [(TOKEN.encode(), TOKEN.encode())]


async def test_verifier_supports_non_ascii_token():
    """Un token con caracteres no ASCII no revienta: compare_digest trabaja con bytes."""
    token = "contraseña-muy-secreta-123"
    verifier = StaticTokenVerifier(token)
    assert await verifier.verify_token(token) is not None
    assert await verifier.verify_token(token + "x") is None


# ── build_auth ──


def test_build_auth_returns_none_when_no_token(tmp_path):
    """Sin token configurado, build_auth devuelve None."""
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    assert build_auth(settings, host="127.0.0.1", port=8765) is None


def test_build_auth_returns_verifier_and_auth_settings(tmp_path):
    """Con token configurado, devuelve (verifier, AuthSettings) listos para MCPServer."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": TOKEN,
        }
    )
    result = build_auth(settings, host="127.0.0.1", port=8765)

    assert result is not None
    verifier, auth_settings = result
    assert isinstance(verifier, StaticTokenVerifier)
    assert auth_settings.issuer_url == AnyHttpUrl("http://127.0.0.1:8765/")
    assert auth_settings.resource_server_url == AnyHttpUrl("http://127.0.0.1:8765/")
    assert auth_settings.required_scopes == ["notebooklm"]
    # validate_token_resource hace que el middleware compruebe el 'aud' del token.
    assert auth_settings.validate_token_resource is True


def test_build_auth_with_wildcard_host_uses_localhost_as_issuer(tmp_path):
    """Con 0.0.0.0 la URL pública del metadata OAuth es localhost (0.0.0.0 no es navegable)."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": TOKEN,
        }
    )
    result = build_auth(settings, host="0.0.0.0", port=9000)

    assert result is not None
    _, auth_settings = result
    assert str(auth_settings.issuer_url) == "http://localhost:9000/"
    assert str(auth_settings.resource_server_url) == "http://localhost:9000/"


def test_build_auth_with_ipv6_host_brackets_issuer(tmp_path):
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": TOKEN,
        }
    )

    result = build_auth(settings, host="::1", port=8765)

    assert result is not None
    _, auth_settings = result
    assert str(auth_settings.issuer_url) == "http://[::1]:8765/"
    assert str(auth_settings.resource_server_url) == "http://[::1]:8765/"


# ── build_transport_security ──


def test_build_transport_security_loopback_defaults(tmp_path):
    """Por defecto en loopback: allowed_hosts/origins incluyen localhost con wildcard de puerto."""
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    ts = build_transport_security(settings, host="127.0.0.1", port=8765)

    assert ts.enable_dns_rebinding_protection is True
    assert ts.allowed_hosts == ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    assert ts.allowed_origins == ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]


def test_build_transport_security_adds_concrete_remote_host(tmp_path):
    """Con una IP concreta se añade ese host a la lista de permitidos."""
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    ts = build_transport_security(settings, host="192.168.1.50", port=9000)

    assert "192.168.1.50:*" in ts.allowed_hosts
    assert "http://192.168.1.50:*" in ts.allowed_origins
    assert "https://192.168.1.50:*" in ts.allowed_origins


def test_build_transport_security_brackets_remote_ipv6_host(tmp_path):
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})

    ts = build_transport_security(settings, host="2001:db8::1", port=9000)

    assert "[2001:db8::1]:*" in ts.allowed_hosts
    assert "http://[2001:db8::1]:*" in ts.allowed_origins
    assert "https://[2001:db8::1]:*" in ts.allowed_origins


def test_build_transport_security_wildcard_keeps_only_loopback(tmp_path):
    """En 0.0.0.0 no se puede saber el Host externo: solo loopback hasta que se configure."""
    settings = Settings.from_env({"NLM_CACHE_DIR": str(tmp_path), "NLM_WORKSPACE": str(tmp_path)})
    ts = build_transport_security(settings, host="0.0.0.0", port=9000)

    assert "127.0.0.1:*" in ts.allowed_hosts
    assert "0.0.0.0:*" not in ts.allowed_hosts


def test_build_transport_security_custom_allowed_hosts_origins(tmp_path):
    """Permite añadir hosts/origins por configuración (NLM_MCP_ALLOWED_HOSTS/ORIGINS)."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_ALLOWED_HOSTS": "example.com:*;api.example.com:*",
            "NLM_MCP_ALLOWED_ORIGINS": "https://example.com;https://app.example.com",
        }
    )
    ts = build_transport_security(settings, host="127.0.0.1", port=8765)

    assert "example.com:*" in ts.allowed_hosts
    assert "api.example.com:*" in ts.allowed_hosts
    assert "https://example.com" in ts.allowed_origins
    assert "https://app.example.com" in ts.allowed_origins


# ── Config: Settings ──


def test_settings_valid_token(tmp_path):
    """Token válido (>=16 chars, sin espacios) se acepta."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": "token-valido-123456",
        }
    )
    assert settings.auth_token == "token-valido-123456"


def test_settings_short_token_raises(tmp_path):
    """Token menor a 16 caracteres lanza error de configuración claro."""
    with pytest.raises(ValueError, match="NLM_MCP_AUTH_TOKEN debe tener al menos 16 caracteres"):
        Settings.from_env(
            {
                "NLM_CACHE_DIR": str(tmp_path),
                "NLM_WORKSPACE": str(tmp_path),
                "NLM_MCP_AUTH_TOKEN": "corto",
            }
        )


def test_settings_token_with_leading_trailing_spaces_raises(tmp_path):
    """Token con espacios al principio/fin lanza error."""
    with pytest.raises(ValueError, match="NLM_MCP_AUTH_TOKEN no debe tener espacios al inicio o final"):
        Settings.from_env(
            {
                "NLM_CACHE_DIR": str(tmp_path),
                "NLM_WORKSPACE": str(tmp_path),
                "NLM_MCP_AUTH_TOKEN": "  token-valido-123456  ",
            }
        )


def test_settings_token_with_control_chars_raises(tmp_path):
    """Un token con salto de línea rompería la cabecera Authorization: se rechaza."""
    with pytest.raises(ValueError, match="NLM_MCP_AUTH_TOKEN no debe contener caracteres de control"):
        Settings.from_env(
            {
                "NLM_CACHE_DIR": str(tmp_path),
                "NLM_WORKSPACE": str(tmp_path),
                "NLM_MCP_AUTH_TOKEN": "token-valido-123456\n",
            }
        )


def test_settings_repr_excludes_auth_token(tmp_path):
    """repr(Settings) no contiene el token (secreto) ni el nombre del campo."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": "token-secreto-123456",
        }
    )
    repr_str = repr(settings)
    assert "token-secreto-123456" not in repr_str
    assert "auth_token" not in repr_str  # field(repr=False) oculta el campo completamente


def test_verifier_repr_excludes_token():
    """El repr del verifier tampoco filtra el secreto (puede acabar en un log)."""
    verifier = StaticTokenVerifier("token-secreto-123456")
    assert "token-secreto-123456" not in repr(verifier)


def test_settings_allowed_hosts_origins_parsed(tmp_path):
    """NLM_MCP_ALLOWED_HOSTS y NLM_MCP_ALLOWED_ORIGINS se parsean como listas separadas por ';'."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_ALLOWED_HOSTS": "host1:*;host2:*",
            "NLM_MCP_ALLOWED_ORIGINS": "https://a.com;https://b.com",
        }
    )
    assert settings.allowed_hosts == ("host1:*", "host2:*")
    assert settings.allowed_origins == ("https://a.com", "https://b.com")


# ── Integración ──


async def test_verifier_and_auth_settings_integration(tmp_path):
    """El verifier devuelve AccessToken compatible con AuthSettings (resource coincide)."""
    settings = Settings.from_env(
        {
            "NLM_CACHE_DIR": str(tmp_path),
            "NLM_WORKSPACE": str(tmp_path),
            "NLM_MCP_AUTH_TOKEN": TOKEN,
        }
    )
    result = build_auth(settings, host="127.0.0.1", port=8765)
    assert result is not None
    verifier, auth_settings = result

    token = await verifier.verify_token(TOKEN)
    assert token is not None
    assert str(token.resource) == str(auth_settings.resource_server_url)
