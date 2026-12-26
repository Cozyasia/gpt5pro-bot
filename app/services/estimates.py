import base64
import hashlib
import hmac
import json
import time


def _encode(data: dict, secret: str) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{signature}"


def issue_estimate_token(*, user_id: int, kind: str, payload: dict, provider: str, credits: int, secret: str, ttl_s: int = 300) -> tuple[str, int]:
    expires_at = int(time.time()) + ttl_s
    body = {"sub": user_id, "kind": kind, "payload": payload, "provider": provider, "credits": credits, "exp": expires_at}
    return _encode(body, secret), expires_at


def verify_estimate_token(token: str, *, user_id: int, kind: str, payload: dict, provider: str, credits: int, secret: str) -> None:
    try:
        raw, signature = token.split(".", 1)
        expected = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid estimate token")
        padded = raw + "=" * (-len(raw) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if int(data["exp"]) < int(time.time()):
            raise ValueError("Estimate expired")
        if data["sub"] != user_id or data["kind"] != kind or data["provider"] != provider or int(data["credits"]) != credits:
            raise ValueError("Estimate does not match request")
        if data["payload"] != payload:
            raise ValueError("Estimate does not match request")
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid or expired estimate token") from exc
