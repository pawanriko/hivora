"""Authenticated provider smoke endpoint (own keys; env keys owner-only)."""

import threading

from rest_framework.response import Response
from rest_framework.views import APIView

from .provider_keys import provider_configured, saved_credentials
from .smoke import PROVIDERS, smoke_provider

_smoke_slot = threading.Lock()


class ProviderSmokeView(APIView):

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"provider"}
            or data["provider"] not in (*PROVIDERS, "all")
        ):
            return Response(
                {"detail": "Supply provider as all, auto, groq, gemini, or openrouter."}, status=400
            )
        if not _smoke_slot.acquire(blocking=False):
            return Response(
                {
                    "detail": "A provider check is already running. Try again when it finishes."
                },
                status=429,
            )
        try:
            if data["provider"] == "all":
                saved = saved_credentials(request.user)
                results = {}
                for name, configured in provider_configured(request.user).items():
                    if not configured:
                        continue
                    check = smoke_provider(name, request.user)
                    error = check["error"] or {}
                    status = {
                        "authentication": "invalid-key" if error.get("http_status") == 401 else "access-denied",
                        "invalid_key": "invalid-key",
                        "invalid_model": "model-unavailable",
                        "model_unavailable": "model-unavailable",
                        "rate_limited": "rate-limited",
                    }.get(error.get("code"), error.get("code", "ok"))
                    results[name] = {
                        "status": status,
                        "source": "Connectors" if name in saved else "environment",
                        "model": check["model"],
                        "http_status": error.get("http_status"),
                    }
                return Response({"providers": results})
            return Response(smoke_provider(data["provider"], request.user))
        finally:
            _smoke_slot.release()
