"""Phase 7: onboarding profile, provider connections, connectors/MCP.

All endpoints are owner-only (default permission). API keys are accepted
write-only, stored Fernet-encrypted, and only ever returned masked.
"""

import ipaddress
import json
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Connector, ProviderConnection, UserProfile
from .secrets_box import decrypt_secret, encrypt_secret, key_unreadable, masked
from .smoke import smoke_provider

PREDEFINED_KINDS = [k for k in ProviderConnection.Kind.values if k != "custom"]
MAX_ANSWER_KEYS = 20


def _bad(message):
    return Response({"detail": message}, status=status.HTTP_400_BAD_REQUEST)


def _clean_str(value, limit):
    return (
        isinstance(value, str)
        and len(value) <= limit
        and "\x00" not in value
    )


def profile_payload(profile):
    return {
        "display_name": profile.display_name,
        "answers": profile.answers,
        "onboarding_completed": profile.onboarding_completed,
        "tour_completed": profile.tour_completed,
    }


class ProfileView(APIView):
    def get(self, request):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        return Response(profile_payload(profile))

    def patch(self, request):
        data = request.data
        if not isinstance(data, dict) or not data:
            return _bad("Supply profile fields to update.")
        allowed = {"display_name", "answers", "onboarding_completed", "tour_completed"}
        if set(data) - allowed:
            return _bad("Unknown profile field.")
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        if "display_name" in data:
            if not _clean_str(data["display_name"], 80):
                return _bad("Name must be text up to 80 characters.")
            profile.display_name = data["display_name"].strip()
        if "answers" in data:
            answers = data["answers"]
            if (
                not isinstance(answers, dict)
                or len(answers) > MAX_ANSWER_KEYS
                or any(
                    not _clean_str(key, 40)
                    or not (
                        _clean_str(value, 200)
                        or (
                            isinstance(value, list)
                            and len(value) <= 10
                            and all(_clean_str(item, 60) for item in value)
                        )
                    )
                    for key, value in answers.items()
                )
            ):
                return _bad("Answers must be short text values.")
            profile.answers = answers
        for flag in ("onboarding_completed", "tour_completed"):
            if flag in data:
                if not isinstance(data[flag], bool):
                    return _bad(flag + " must be true or false.")
                setattr(profile, flag, data[flag])
        profile.save()
        return Response(profile_payload(profile))


def connection_payload(conn):
    key = decrypt_secret(conn.api_key_encrypted)
    return {
        "id": conn.pk,
        "kind": conn.kind,
        "name": conn.name,
        "base_url": conn.base_url,
        "model": conn.model,
        "enabled": conn.enabled,
        "has_key": bool(key),
        "key_hint": masked(key),
        "key_unreadable": key_unreadable(conn.api_key_encrypted),
        "stored_only": conn.kind not in ("openrouter", "gemini", "groq"),
        "created_at": conn.created_at.isoformat(),
        "updated_at": conn.updated_at.isoformat(),
    }


def _validate_connection(data, partial=False):
    """Return (cleaned, error_response). api_key stays write-only."""
    if not isinstance(data, dict) or not data:
        return None, _bad("Supply connection fields.")
    allowed = {"kind", "name", "base_url", "model", "api_key", "enabled"}
    if set(data) - allowed:
        return None, _bad("Unknown connection field.")
    cleaned = {}
    if "kind" in data:
        if data["kind"] not in ProviderConnection.Kind.values:
            return None, _bad("Unknown provider kind.")
        cleaned["kind"] = data["kind"]
    elif not partial:
        return None, _bad("kind is required.")
    for field, limit in (("name", 80), ("model", 120)):
        if field in data:
            if not _clean_str(data[field], limit):
                return None, _bad(field + " is too long or invalid.")
            cleaned[field] = data[field].strip()
    if "base_url" in data:
        url = data["base_url"]
        if not _clean_str(url, 500):
            return None, _bad("base_url is invalid.")
        url = url.strip()
        if url:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                return None, _bad("base_url must be an http(s) URL.")
        cleaned["base_url"] = url
    if "api_key" in data:
        if not _clean_str(data["api_key"], 1000):
            return None, _bad("api_key is invalid.")
        api_key = data["api_key"].strip()
        if api_key and any(not 33 <= ord(ch) <= 126 for ch in api_key):
            return None, _bad(
                "API key me spaces ya invalid characters hain — pura key ek line me paste karo."
            )
        cleaned["api_key"] = api_key
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            return None, _bad("enabled must be true or false.")
        cleaned["enabled"] = data["enabled"]
    kind = cleaned.get("kind")
    if kind == "custom" and not partial:
        if not cleaned.get("name"):
            return None, _bad("Custom provider needs a name.")
        if not cleaned.get("base_url"):
            return None, _bad("Custom provider needs a base URL.")
    return cleaned, None


class ProviderConnectionList(APIView):
    def get(self, request):
        conns = ProviderConnection.objects.filter(user=request.user)
        return Response([connection_payload(c) for c in conns])

    def post(self, request):
        cleaned, error = _validate_connection(request.data)
        if error:
            return error
        api_key = cleaned.pop("api_key", "")
        if cleaned["kind"] == "custom":
            conn = ProviderConnection(user=request.user, **cleaned)
            created = True
        else:
            conn, created = ProviderConnection.objects.get_or_create(
                user=request.user, kind=cleaned["kind"], defaults=cleaned
            )
            if not created:
                for field, value in cleaned.items():
                    if field != "kind":
                        setattr(conn, field, value)
        if api_key:
            conn.api_key_encrypted = encrypt_secret(api_key)
        conn.save()
        return Response(
            connection_payload(conn),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ProviderConnectionDetail(APIView):
    def _get(self, request, pk):
        return get_object_or_404(ProviderConnection, pk=pk, user=request.user)

    def patch(self, request, pk):
        conn = self._get(request, pk)
        cleaned, error = _validate_connection(request.data, partial=True)
        if error:
            return error
        if "kind" in cleaned and cleaned["kind"] != conn.kind:
            return _bad("kind cannot be changed after creation; delete and re-add instead.")
        cleaned.pop("kind", None)
        api_key = cleaned.pop("api_key", None)
        for field, value in cleaned.items():
            setattr(conn, field, value)
        if api_key is not None:
            conn.api_key_encrypted = encrypt_secret(api_key) if api_key else ""
        conn.save()
        return Response(connection_payload(conn))

    def delete(self, request, pk):
        self._get(request, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ProviderConnectionTest(APIView):
    """Test one saved connection with its own key (free providers only)."""

    def post(self, request, pk):
        conn = get_object_or_404(ProviderConnection, pk=pk, user=request.user)
        if conn.kind not in ("openrouter", "gemini", "groq"):
            return Response({
                "ok": False, "provider": conn.kind, "model": conn.model or None,
                "latency_ms": None, "prompt_tokens": None, "completion_tokens": None,
                "stored_only": True,
                "error": {
                    "code": "stored_only",
                    "message": "Stored only — Hivora is key ko test ya use nahi karta. "
                               "Free providers (OpenRouter/Gemini/Groq) test ho sakte hain.",
                    "http_status": None,
                },
            })
        if key_unreadable(conn.api_key_encrypted):
            return Response({
                "ok": False, "provider": conn.kind, "model": conn.model or None,
                "latency_ms": None, "prompt_tokens": None, "completion_tokens": None,
                "stored_only": False,
                "error": {
                    "code": "key_unreadable",
                    "message": "Saved key padhi nahi ja rahi (server secret badal gaya hoga). "
                               "Key dobara paste karke save karo.",
                    "http_status": None,
                },
            })
        key = decrypt_secret(conn.api_key_encrypted)
        credential = {"key": key, "model": conn.model or ""} if key else None
        result = smoke_provider(conn.kind, request.user, credential=credential)
        result["stored_only"] = False
        return Response(result)


def connector_payload(conn):
    return {
        "id": conn.pk,
        "kind": conn.kind,
        "name": conn.name,
        "description": conn.description,
        "transport": conn.transport,
        "url": conn.url,
        "command": conn.command,
        "args": conn.args,
        "enabled": conn.enabled,
        "status": conn.status,
        "tools_count": conn.tools_count,
        "last_error": conn.last_error,
        "last_checked_at": conn.last_checked_at.isoformat()
        if conn.last_checked_at
        else None,
        "created_at": conn.created_at.isoformat(),
        "updated_at": conn.updated_at.isoformat(),
    }


def _validate_connector(data, partial=False, existing=None):
    if not isinstance(data, dict) or not data:
        return None, _bad("Supply connector fields.")
    allowed = {"kind", "name", "description", "transport", "url", "command", "args", "enabled"}
    if set(data) - allowed:
        return None, _bad("Unknown connector field.")
    cleaned = {}
    if "kind" in data:
        if data["kind"] not in Connector.Kind.values:
            return None, _bad("kind must be mcp or plugin.")
        cleaned["kind"] = data["kind"]
    if "transport" in data:
        if data["transport"] not in Connector.Transport.values:
            return None, _bad("transport must be http or stdio.")
        cleaned["transport"] = data["transport"]
    for field, limit in (("name", 80), ("description", 300), ("command", 500)):
        if field in data:
            if not _clean_str(data[field], limit):
                return None, _bad(field + " is too long or invalid.")
            cleaned[field] = data[field].strip()
    if "url" in data:
        url = data["url"]
        if not _clean_str(url, 500):
            return None, _bad("url is invalid.")
        url = url.strip()
        if url:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                return None, _bad("url must be an http(s) URL.")
        cleaned["url"] = url
    if "args" in data:
        args = data["args"]
        if not (
            isinstance(args, list)
            and len(args) <= 20
            and all(_clean_str(arg, 200) for arg in args)
        ):
            return None, _bad("args must be a list of short strings.")
        cleaned["args"] = args
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            return None, _bad("enabled must be true or false.")
        cleaned["enabled"] = data["enabled"]

    merged = {
        "kind": getattr(existing, "kind", "mcp"),
        "transport": getattr(existing, "transport", "http"),
        "name": getattr(existing, "name", ""),
        "url": getattr(existing, "url", ""),
        "command": getattr(existing, "command", ""),
    }
    merged.update({k: cleaned[k] for k in merged if k in cleaned})
    if not merged["name"]:
        return None, _bad("Connector needs a name.")
    if merged["transport"] == "http" and not merged["url"]:
        return None, _bad("HTTP connector needs a URL.")
    if merged["transport"] == "stdio" and not merged["command"]:
        return None, _bad("Stdio connector needs a command.")
    return cleaned, None


class ConnectorList(APIView):
    def get(self, request):
        conns = Connector.objects.filter(user=request.user)
        return Response([connector_payload(c) for c in conns])

    def post(self, request):
        cleaned, error = _validate_connector(request.data)
        if error:
            return error
        conn = Connector(user=request.user, **cleaned)
        if conn.transport == Connector.Transport.STDIO:
            conn.status = Connector.Status.STORED
        conn.save()
        return Response(connector_payload(conn), status=status.HTTP_201_CREATED)


class ConnectorDetail(APIView):
    def _get(self, request, pk):
        return get_object_or_404(Connector, pk=pk, user=request.user)

    def patch(self, request, pk):
        conn = self._get(request, pk)
        cleaned, error = _validate_connector(request.data, partial=True, existing=conn)
        if error:
            return error
        for field, value in cleaned.items():
            setattr(conn, field, value)
        if conn.transport == Connector.Transport.STDIO:
            conn.status = Connector.Status.STORED
            conn.tools_count = None
        elif "url" in cleaned or "transport" in cleaned:
            conn.status = Connector.Status.UNTESTED
            conn.tools_count = None
            conn.last_error = ""
        conn.save()
        return Response(connector_payload(conn))

    def delete(self, request, pk):
        self._get(request, pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def _resolve_public(url):
    """Resolve host; return first IP only if EVERY address is public.

    The returned IP is pinned for the actual connection, so a DNS answer
    that changes between check and connect (rebinding) cannot redirect
    the request to a private target.
    """
    host = urlsplit(url).hostname
    if not host:
        return None
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return None
    ips = []
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0])
        except ValueError:
            return None
        if (
            addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_reserved or addr.is_multicast or addr.is_unspecified
        ):
            return None
        ips.append(info[4][0])
    return ips[0] if ips else None


def _public_host(url):
    return _resolve_public(url) is not None


class _McpError(Exception):
    """Sanitized MCP failure; message is safe to show the user."""


def _mcp_call(url, method, params=None, session_id=None, notification=False):
    """One MCP JSON-RPC POST to the pinned public IP. No redirects."""
    import http.client
    import ssl

    parts = urlsplit(url)
    ip = _resolve_public(url)
    if ip is None:
        raise _McpError("URL does not resolve to a public address.")
    payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if not notification:
        payload["id"] = 1
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Host": parts.netloc,
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        if parts.scheme == "https":
            context = ssl.create_default_context()
            raw = socket.create_connection((ip, port), timeout=6)
            sock = context.wrap_socket(raw, server_hostname=parts.hostname)
            conn = http.client.HTTPSConnection(parts.hostname, port, timeout=6)
            conn.sock = sock
        else:
            conn = http.client.HTTPConnection(ip, port, timeout=6)
        conn.request("POST", path, body=json.dumps(payload).encode(), headers=headers)
        response = conn.getresponse()
        body = response.read(200_001).decode("utf-8", "replace")
        new_session = response.getheader("Mcp-Session-Id") or session_id
        status_code = response.status
        conn.close()
    except (TimeoutError, socket.timeout):
        raise _McpError("MCP server did not respond in time (timeout).") from None
    except (OSError, http.client.HTTPException):
        raise _McpError("Could not reach the MCP server (network error).") from None
    if 300 <= status_code < 400:
        raise _McpError(f"MCP server redirected (HTTP {status_code}); redirects are not followed.")
    if notification:
        if status_code >= 400:
            raise _McpError(f"MCP server rejected the request (HTTP {status_code}).")
        return {}, new_session
    if status_code >= 400:
        raise _McpError(f"MCP server returned HTTP {status_code}.")
    if len(body) > 200_000:
        raise _McpError("MCP response was too large.")
    # Streamable HTTP may answer as SSE: take the last data: line.
    if body.lstrip().startswith(("event:", "data:")):
        data_lines = [
            line[5:].strip() for line in body.splitlines() if line.startswith("data:")
        ]
        body = data_lines[-1] if data_lines else "{}"
    try:
        return json.loads(body), new_session
    except ValueError:
        raise _McpError("MCP server returned an invalid response.") from None


class ConnectorTest(APIView):
    """Real MCP check for HTTP servers: initialize, initialized, tools/list."""

    def post(self, request, pk):
        conn = get_object_or_404(Connector, pk=pk, user=request.user)
        conn.last_checked_at = timezone.now()
        if not conn.enabled:
            conn.status = Connector.Status.ERROR
            conn.last_error = "Connector disabled hai — pehle Enable karo, phir test karo."
            conn.save()
            return Response(connector_payload(conn))
        if conn.kind == Connector.Kind.PLUGIN:
            conn.status = Connector.Status.STORED
            conn.last_error = "Plugins configuration only hain; Hivora inhe run nahi karta."
            conn.save()
            return Response(connector_payload(conn))
        if conn.transport == Connector.Transport.STDIO:
            conn.status = Connector.Status.STORED
            conn.last_error = "Stdio servers are stored only; Hivora does not run local commands."
            conn.save()
            return Response(connector_payload(conn))
        if not _public_host(conn.url):
            conn.status = Connector.Status.ERROR
            conn.last_error = "URL does not resolve to a public address."
            conn.save()
            return Response(connector_payload(conn))
        try:
            init, session_id = _mcp_call(
                conn.url,
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "Hivora", "version": "0.8.1"},
                },
            )
            if not isinstance(init, dict) or "error" in init or "result" not in init:
                raise _McpError("MCP initialize failed — server ne valid jawab nahi diya.")
            _mcp_call(conn.url, "notifications/initialized", {}, session_id,
                      notification=True)
            tools, _ = _mcp_call(conn.url, "tools/list", {}, session_id)
            listed = tools.get("result", {}).get("tools") if isinstance(tools, dict) else None
            if not isinstance(listed, list):
                raise _McpError("MCP tools/list failed — server reachable hai par tools nahi mile.")
            conn.status = Connector.Status.OK
            conn.tools_count = len(listed)
            conn.last_error = ""
        except _McpError as exc:
            conn.status = Connector.Status.ERROR
            conn.tools_count = None
            conn.last_error = str(exc)[:300]
        except Exception:
            conn.status = Connector.Status.ERROR
            conn.tools_count = None
            conn.last_error = "MCP test failed unexpectedly."
        conn.save()
        return Response(connector_payload(conn))
