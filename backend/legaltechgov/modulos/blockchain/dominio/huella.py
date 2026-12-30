"""Huella de un registro según S7.

1. El contenido se convierte a JSON canónico (RFC 8785): mismo contenido → mismos bytes.
2. Se antepone una sal aleatoria de 32 bytes: sin ella no se puede adivinar el contenido a partir de la huella.
3. huella = SHA-256(sal || JSON canónico);  hoja Merkle = SHA-256(0x00 || huella).
"""

from __future__ import annotations

import hashlib
import secrets

import rfc8785

from legaltechgov.modulos.blockchain.dominio.merkle import leaf_hash


def nueva_sal() -> str:
    return secrets.token_hex(32)


def huella(contenido: dict, sal_hex: str) -> bytes:
    sal = bytes.fromhex(sal_hex)
    if len(sal) != 32:
        raise ValueError("S7 exige una sal de 32 bytes")
    return hashlib.sha256(sal + rfc8785.dumps(contenido)).digest()


def hoja(contenido: dict, sal_hex: str) -> bytes:
    return leaf_hash(huella(contenido, sal_hex))
