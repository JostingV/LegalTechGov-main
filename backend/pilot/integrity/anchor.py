"""Puerto de anclaje y adaptador Hyperledger Besu (red permisionada QBFT).

Solo se envía a la cadena: identificador del lote (bytes32), raíz Merkle y número
de registros. Ningún documento, nombre ni número de causa sale del registro
off-chain (invariantes 4 y 5).
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import get_settings
from ..db import anchor_config, transaction

log = logging.getLogger("pilot.anchor")
ARTIFACT = Path(__file__).with_name("contracts") / "AuditAnchor.json"


class AnchorUnavailable(Exception):
    """La red blockchain no está disponible; el lote queda ANCHOR_PENDING."""


@dataclass(frozen=True)
class AnchorReceipt:
    tx_hash: str
    block_number: int
    chain_id: int
    contract_address: str
    backend: str = "besu"
    channel: str = ""


@dataclass(frozen=True)
class OnChainRoot:
    root: str
    record_count: int
    anchored_at: int
    submitter: str
    contract_address: str
    chain_id: int
    backend: str = "besu"
    channel: str = ""
    closed_at: str | None = None
    schema_version: int = 1
    tx_hash: str | None = None
    block_number: int | None = None


class AnchorPort(Protocol):
    name: str

    def anchor(self, batch_key: str, root_hex: str, record_count: int) -> AnchorReceipt: ...

    def lookup(self, batch_key: str) -> OnChainRoot | None: ...

    def status(self) -> dict: ...


def _to_bytes32(value: str) -> bytes:
    raw = bytes.fromhex(value[2:] if value.startswith("0x") else value)
    if len(raw) != 32:
        raise ValueError("se esperaban 32 bytes")
    return raw


class BesuAnchor:
    """Adaptador web3 hacia el contrato AuditAnchor desplegado en Besu."""

    name = "hyperledger-besu-qbft"
    backend = "besu"

    def __init__(self, rpc_url: str, private_key: str):
        self.rpc_url = rpc_url
        self.private_key = private_key
        self._artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
        self._lock = threading.Lock()
        self._w3 = None
        self._contract = None
        self._account = None

    # ── conexión y despliegue ────────────────────────────────────────────
    def _connect(self):
        if not self.private_key:
            raise AnchorUnavailable("anchor_key_not_configured")
        from web3 import Web3

        if self._w3 is None:
            options={'timeout':10}
            if self.rpc_url.startswith('https://'):
                settings=get_settings()
                options.update(verify=settings.service_tls_ca,cert=(settings.service_tls_cert,settings.service_tls_key),
                    headers={'Authorization':'Bearer '+Path(settings.blockchain_token_file).read_text().strip()})
            import requests
            session=requests.Session();session.trust_env=False
            self._w3 = Web3(Web3.HTTPProvider(self.rpc_url,request_kwargs=options,session=session))
            self._account = self._w3.eth.account.from_key(self.private_key)
        try:
            if not self._w3.is_connected():
                raise AnchorUnavailable("rpc_unreachable")
        except Exception as exc:  # noqa: BLE001 - cualquier fallo de red es indisponibilidad
            raise AnchorUnavailable("rpc_unreachable") from exc
        return self._w3

    def _send(self, w3, tx: dict):
        signed = self._account.sign_transaction(tx)
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=60, poll_latency=0.5)
        if receipt.status != 1:
            raise AnchorUnavailable("transaction_reverted")
        return receipt

    def _base_tx(self, w3) -> dict:
        return {
            "from": self._account.address,
            "nonce": w3.eth.get_transaction_count(self._account.address, "pending"),
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        }

    def _ensure_contract(self, *, deploy=False, address_override=None):
        w3 = self._connect()
        if address_override:
            if not w3.eth.get_code(address_override):
                raise AnchorUnavailable("anchored_contract_missing")
            return w3, w3.eth.contract(address=address_override, abi=self._artifact["abi"])
        if self._contract is not None:
            return w3, self._contract
        chain_id = w3.eth.chain_id
        key = f"contract:{chain_id}"
        with transaction() as conn:
            row = conn.execute(select(anchor_config.c.value).where(anchor_config.c.key == key)).first()
        address = row.value if row else ""
        if address and w3.eth.get_code(address) in (b"", b"\x00"):
            raise AnchorUnavailable("anchored_contract_missing")
        if not address:
            if not deploy:
                raise AnchorUnavailable("contract_not_deployed")
            factory = w3.eth.contract(abi=self._artifact["abi"], bytecode=self._artifact["bytecode"])
            tx = factory.constructor().build_transaction(self._base_tx(w3))
            receipt = self._send(w3, tx)
            address = receipt.contractAddress
            with transaction() as conn:
                stmt = pg_insert(anchor_config).values(key=key, value=address)
                conn.execute(stmt.on_conflict_do_update(index_elements=[anchor_config.c.key], set_={"value": address}))
            log.info("contrato AuditAnchor desplegado en %s (chain %s)", address, chain_id)
        self._contract = w3.eth.contract(address=address, abi=self._artifact["abi"])
        return w3, self._contract

    # ── operaciones del puerto ───────────────────────────────────────────
    def anchor(self, batch_key: str, root_hex: str, record_count: int) -> AnchorReceipt:
        with self._lock:
            w3, contract = self._ensure_contract(deploy=True)
            tx = contract.functions.registerRoot(
                _to_bytes32(batch_key), _to_bytes32(root_hex), int(record_count)
            ).build_transaction(self._base_tx(w3))
            receipt = self._send(w3, tx)
            return AnchorReceipt(
                tx_hash=receipt.transactionHash.hex() if hasattr(receipt.transactionHash, "hex") else str(receipt.transactionHash),
                block_number=int(receipt.blockNumber),
                chain_id=int(w3.eth.chain_id),
                contract_address=contract.address,
            )

    def lookup(self, batch_key: str, *, contract_address=None) -> OnChainRoot | None:
        try:
            w3, contract = self._ensure_contract(address_override=contract_address)
        except AnchorUnavailable as exc:
            if str(exc)=='contract_not_deployed' and not contract_address:
                return None
            raise
        root, count, anchored_at, submitter = contract.functions.getRoot(_to_bytes32(batch_key)).call()
        if anchored_at == 0:
            return None
        return OnChainRoot(
            root=root.hex().removeprefix("0x"),
            record_count=int(count),
            anchored_at=int(anchored_at),
            submitter=submitter,
            contract_address=contract.address,
            chain_id=int(w3.eth.chain_id),
        )

    def status(self) -> dict:
        try:
            w3, contract = self._ensure_contract()
            return {
                "adapter": self.name,
                "available": True,
                "chain_id": int(w3.eth.chain_id),
                "block_number": int(w3.eth.block_number),
                "contract_address": contract.address,
                "consensus": "QBFT",
            }
        except AnchorUnavailable as exc:
            return {"adapter": self.name, "available": False, "reason": str(exc)}
        except Exception:  # noqa: BLE001
            log.exception("estado del anclaje no disponible")
            return {"adapter": self.name, "available": False, "reason": "unexpected_error"}


_ANCHORS = {}


def get_anchor(backend: str | None = None):
    settings = get_settings()
    backend = backend or settings.anchor_backend
    if backend not in _ANCHORS:
        if backend == "fabric":
            from .fabric import FabricAnchor
            _ANCHORS[backend] = FabricAnchor(settings)
        elif backend == "besu":
            _ANCHORS[backend] = BesuAnchor(settings.besu_rpc_url, settings.anchor_private_key)
        else:
            raise AnchorUnavailable("unsupported_anchor_backend")
    return _ANCHORS[backend]
