"""Encryption for the few credentials people enter in the interface. The key never touches the database.

It is derived from CONNECTIONS_KEY, or from LOCAL_AUTH_SECRET when that is not set. Both live in a Kubernetes Secret, so a copy
of the database alone opens nothing. A value is tied to the record it belongs to and cannot be moved to another one.
"""
from __future__ import annotations

import base64
import binascii
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import settings

VERSION = "v1"


class BoxError(Exception):
    """A stable code. Never carries the content."""
    def __init__(self, code): self.code = code; super().__init__(code)


class Box:
    def __init__(self, secret: str):
        if len(secret) < 32: raise BoxError("connections_key_missing")
        self._aes = AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=b"aiops", info=b"connections-v1").derive(secret.encode()))

    def seal(self, value, owner: str) -> str:
        nonce = os.urandom(12)
        return VERSION + "." + base64.b64encode(nonce + self._aes.encrypt(nonce, json.dumps(value).encode(), owner.encode())).decode()

    def open(self, sealed: str, owner: str):
        try:
            version, _, body = sealed.partition(".")
            raw = base64.b64decode(body, validate=True)
            if version != VERSION or len(raw) < 28: raise ValueError()
            return json.loads(self._aes.decrypt(raw[:12], raw[12:], owner.encode()))
        except (InvalidTag, ValueError, binascii.Error, AttributeError): raise BoxError("connection_unreadable") from None


def box() -> Box:
    return Box(settings.connections_key or settings.local_auth_secret)
