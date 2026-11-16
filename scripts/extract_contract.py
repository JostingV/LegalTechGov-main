"""Extrae ABI y bytecode de la salida --combined-json de solc."""

import json
import sys

source, target = sys.argv[1], sys.argv[2]
with open(source, encoding="utf-8") as fh:
    combined = json.load(fh)
key = next(name for name in combined["contracts"] if name.endswith(":AuditAnchor"))
contract = combined["contracts"][key]
abi = contract["abi"]
if isinstance(abi, str):
    abi = json.loads(abi)
artifact = {
    "contractName": "AuditAnchor",
    "compiler": combined.get("version", "solc 0.8.24"),
    "evmVersion": "paris",
    "abi": abi,
    "bytecode": "0x" + contract["bin"],
}
with open(target, "w", encoding="utf-8") as fh:
    json.dump(artifact, fh, indent=2)
