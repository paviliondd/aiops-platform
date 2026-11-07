import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import settings

good_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(roles, *, username="tester", key=None, **overrides):
    now = int(time.time())
    claims = {
        "sub": f"sub-{username}",
        "preferred_username": username,
        "email": f"{username}@example.local",
        "iss": settings.oidc_issuer,
        "azp": settings.oidc_client_id,
        "iat": now,
        "exp": now + 600,
        "realm_access": {"roles": roles},
    }
    claims.update(overrides)
    return jwt.encode(claims, key or good_key, algorithm="RS256")


def bearer(token):
    return {"Authorization": f"Bearer {token}"}
