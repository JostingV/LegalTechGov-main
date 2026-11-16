#!/usr/bin/env bash
# Red blockchain permisionada del piloto: Hyperledger Besu con consenso QBFT.
# En el primer arranque genera el génesis y la clave del validador; después
# reutiliza el estado persistido en el volumen.
set -euo pipefail

DATA=/var/lib/ltg-besu
mkdir -p "$DATA"

if [ ! -f "$DATA/genesis.json" ]; then
  echo "[besu] Generando génesis QBFT y clave del validador…"
  rm -rf /tmp/network
  besu operator generate-blockchain-config \
    --config-file=/config/qbft-config.json \
    --to=/tmp/network \
    --private-key-file-name=key
  cp /tmp/network/genesis.json "$DATA/genesis.json"
  cp /tmp/network/keys/*/key "$DATA/key"
fi

exec besu \
  --data-path="$DATA/chain" \
  --genesis-file="$DATA/genesis.json" \
  --node-private-key-file="$DATA/key" \
  --min-gas-price=0 \
  --rpc-http-enabled \
  --rpc-http-host=0.0.0.0 \
  --rpc-http-port=8545 \
  --rpc-http-api=ETH,NET,QBFT,WEB3 \
  --host-allowlist="*" \
  --discovery-enabled=false \
  --metrics-enabled=false \
  --logging=INFO
