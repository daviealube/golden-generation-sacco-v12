import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed


class SupabaseUser:
    """Minimal authenticated principal; authorization is added only from trusted server-side data."""
    is_authenticated = True
    is_anonymous = False

    def __init__(self, payload):
        self.id = payload["id"]
        self.pk = self.id
        self.email = payload.get("email")
        self.app_metadata = payload.get("app_metadata") or {}
        self.user_metadata = payload.get("user_metadata") or {}
        self.aud = payload.get("aud")


class SupabaseTokenAuthentication(BaseAuthentication):
    """Validate access tokens against Supabase Auth, never by trusting browser claims."""

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            raise AuthenticationFailed("Invalid authorization header.")
        try:
            token = parts[1].decode("ascii")
        except UnicodeDecodeError as exc:
            raise AuthenticationFailed("Invalid access token.") from exc

        req = Request(
            settings.SUPABASE_URL + "/auth/v1/user",
            headers={
                "apikey": settings.SUPABASE_ANON_KEY,
                "Authorization": "Bearer " + token,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urlopen(req, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code in (400, 401, 403):
                raise AuthenticationFailed("Session is invalid or has expired.") from exc
            raise AuthenticationFailed("Authentication service is temporarily unavailable.") from exc
        except (URLError, TimeoutError, ValueError, OSError) as exc:
            raise AuthenticationFailed("Could not verify the session. Please retry.") from exc

        if not isinstance(payload, dict) or not payload.get("id"):
            raise AuthenticationFailed("Authentication service returned an invalid identity.")
        return (SupabaseUser(payload), token)

    def authenticate_header(self, request):
        return "Bearer"
