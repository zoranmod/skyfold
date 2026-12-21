"""Ordered Favorites snapshot shared by Skyfold and its optional Mac companion."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_BYTES = 16 * 1024 * 1024
MAGIC = b"Skyfold/Favorites/1\0"


def pairing_key(code: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise ValueError("Invalid pairing code")
    key = base64.urlsafe_b64decode(code + "=")
    if base64.urlsafe_b64encode(key)[:-1].decode() != code or len(set(key)) < 8:
        raise ValueError("Invalid pairing code")
    return key


def filename(key: bytes) -> str:
    return "Skyfold-Favorites-" + hashlib.sha256(MAGIC + key).hexdigest()[:24] + ".sff"


def validate(tree: list) -> int:
    """Reject an incomplete tree as a unit. Never merge equal titles or URLs."""
    nodes = links = 0

    def string(value, limit):
        if (not isinstance(value, str) or not value.strip() or len(value) > limit
                or any(ord(c) < 32 or ord(c) == 127 for c in value)):
            raise ValueError("Invalid bookmark text")
        value.encode("utf-8")

    def visit(rows, depth):
        nonlocal nodes, links
        if not isinstance(rows, list) or depth > 64:
            raise ValueError("Invalid folder")
        for node in rows:
            nodes += 1
            if nodes > 100_000 or not isinstance(node, dict):
                raise ValueError("Invalid node")
            string(node.get("title"), 4096)
            if set(node) == {"title", "children"}:
                visit(node["children"], depth + 1)
            elif set(node) == {"title", "url"}:
                url = node["url"]
                string(url, 16384)
                u = urlsplit(url)
                if (u.scheme not in ("http", "https") or not u.hostname or u.username is not None
                        or "\\" in u.netloc or any(c.isspace() for c in u.netloc)
                        or url != url.strip() or u.port == 0):
                    raise ValueError("Invalid address")
                links += 1
            else:
                raise ValueError("Invalid fields")

    visit(tree, 0)
    if not links:
        raise ValueError("No links")
    return links


def encode(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def seal(key: bytes, revision: int, tree: list) -> bytes:
    validate(tree)
    if type(revision) is not int or revision <= 0:
        raise ValueError("Invalid revision")
    message = encode([revision, tree])
    if len(message) > MAX_BYTES:
        raise ValueError("Snapshot too large")
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, message, MAGIC)


def unseal(key: bytes, packet: bytes) -> tuple[int, list]:
    if not packet.startswith(MAGIC) or len(packet) > MAX_BYTES + len(MAGIC) + 28:
        raise ValueError("Invalid envelope")
    body = packet[len(MAGIC):]
    message = AESGCM(key).decrypt(body[:12], body[12:], MAGIC)
    revision, tree = json.loads(message)
    if type(revision) is not int or revision <= 0 or encode([revision, tree]) != message:
        raise ValueError("Invalid snapshot")
    validate(tree)
    return revision, tree


def read_packet(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing packet")
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + len(MAGIC) + 29)
