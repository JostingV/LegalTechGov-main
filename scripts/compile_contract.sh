#!/usr/bin/env sh
# Compila el contrato de anclaje con el compilador oficial de Solidity en Docker
# y genera backend/pilot/integrity/contracts/AuditAnchor.json (ABI + bytecode).
# Uso: sh scripts/compile_contract.sh
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/backend/pilot/integrity/contracts"
docker run --rm -v "$DIR:/src" ethereum/solc:0.8.24 \
  --evm-version paris --optimize --optimize-runs 200 \
  --combined-json abi,bin /src/AuditAnchor.sol > "$DIR/AuditAnchor.combined.json"
cd "$ROOT"
REL=backend/pilot/integrity/contracts
python scripts/extract_contract.py "$REL/AuditAnchor.combined.json" "$REL/AuditAnchor.json"
rm -f "$REL/AuditAnchor.combined.json"
echo "Contrato compilado en $DIR/AuditAnchor.json"
