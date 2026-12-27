from django.conf import settings
from django.http import JsonResponse
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    def get(self, request):
        return JsonResponse({"status": "ok", "service": "golden-generation-sacco-api", "version": "v1"})


class SessionView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # Deliberately do not return access/refresh tokens or trust browser-supplied role values.
        return Response({
            "authenticated": True,
            "user_id": str(request.user.id),
            "audience": request.user.aud,
            "authorization": "pending_server_side_role_mapping",
        })
