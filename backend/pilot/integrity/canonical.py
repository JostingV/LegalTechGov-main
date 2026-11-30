"""S7: JCS RFC 8785, random 256-bit salt, then domain-separated Merkle leaf."""
import hashlib
import rfc8785
from integration import canonical_json
from .merkle import leaf_hash

def record_digest(payload: dict, salt_hex: str) -> bytes:
    salt = bytes.fromhex(salt_hex)
    if len(salt) != 32:
        raise ValueError('S7 requires a 32-byte salt')
    return hashlib.sha256(salt + rfc8785.dumps(payload)).digest()

def compute_leaf(payload: dict, salt_hex: str, schema_version: int = 1) -> bytes:
    if schema_version == 1:
        return leaf_hash(bytes.fromhex(salt_hex) + canonical_json(payload).encode('utf-8'))
    if schema_version != 2:
        raise ValueError('unsupported_integrity_schema')
    return leaf_hash(record_digest(payload, salt_hex))
