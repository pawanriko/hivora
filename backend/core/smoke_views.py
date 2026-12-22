"""Owner-only provider smoke endpoint."""

import threading

from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import IsOwner
from .smoke import PROVIDERS, smoke_provider

_smoke_slot = threading.Lock()


class ProviderSmokeView(APIView):
    permission_classes = (IsOwner,)

    def post(self, request):
        data = request.data
        if (
            not isinstance(data, dict)
            or set(data) != {"provider"}
            or data["provider"] not in PROVIDERS
        ):
            return Response(
                {"detail": "Supply provider as auto, groq, gemini, or openrouter."}, status=400
            )
        if not _smoke_slot.acquire(blocking=False):
            return Response(
                {
                    "detail": "A provider check is already running. Try again when it finishes."
                },
                status=429,
            )
        try:
            return Response(smoke_provider(data["provider"], request.user))
        finally:
            _smoke_slot.release()
