#!/usr/bin/env bash
set -euo pipefail
export CORE_PEER_TLS_ENABLED=true CORE_PEER_LOCALMSPID=CJMSP
export CORE_PEER_ADDRESS=peer0.cj.legaltech.local:7051
export CORE_PEER_TLS_ROOTCERT_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/peers/peer0.cj.legaltech.local/tls/ca.crt
export CORE_PEER_TLS_CLIENTAUTHREQUIRED=true
export CORE_PEER_TLS_CLIENTCERT_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/users/User1@cj.legaltech.local/tls/client.crt
export CORE_PEER_TLS_CLIENTKEY_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/users/User1@cj.legaltech.local/tls/client.key
export CORE_PEER_MSPCONFIGPATH=/network/crypto/peerOrganizations/cj.legaltech.local/users/User2@cj.legaltech.local/msp
ORDERER_CA=/network/crypto/ordererOrganizations/orderer.legaltech.local/orderers/orderer.orderer.legaltech.local/tls/ca.crt
ARGS='{"Args":["registrarRaiz","aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","1","2026-11-24T00:00:00Z","2"]}'
if peer chaincode invoke -C legaltech -n auditanchor -c "$ARGS" -o fabric-orderer:7050 --clientauth --certfile "$CORE_PEER_TLS_CLIENTCERT_FILE" --keyfile "$CORE_PEER_TLS_CLIENTKEY_FILE" --tls --cafile "$ORDERER_CA" > /tmp/forbidden-result 2>&1; then
  echo 'FAIL: non-anchor identity wrote a root'
  exit 1
fi
if ! grep -q FORBIDDEN_WRITER /tmp/forbidden-result; then
  cat /tmp/forbidden-result
  exit 1
fi
echo 'PASS: MSP member without anchor identity cannot register a root'

export CORE_PEER_MSPCONFIGPATH=/network/crypto/peerOrganizations/cj.legaltech.local/users/User1@cj.legaltech.local/msp
BATCH=$(printf '%s-%s' "$(date +%s%N)" "$RANDOM" | sha256sum | cut -d' ' -f1)
ARGS=$(printf '{"Args":["registrarRaiz","%s","%s","1","2026-11-24T00:00:00Z","2"]}' "$BATCH" "$BATCH")
PEER1_CA=/network/crypto/peerOrganizations/cj.legaltech.local/peers/peer1.cj.legaltech.local/tls/ca.crt
peer chaincode invoke -C legaltech -n auditanchor -c "$ARGS" -o fabric-orderer:7050 --clientauth --certfile "$CORE_PEER_TLS_CLIENTCERT_FILE" --keyfile "$CORE_PEER_TLS_CLIENTKEY_FILE" --tls --cafile "$ORDERER_CA" \
  --peerAddresses peer0.cj.legaltech.local:7051 --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE" \
  --peerAddresses peer1.cj.legaltech.local:7051 --tlsRootCertFiles "$PEER1_CA" --waitForEvent
QUERY=$(printf '{"Args":["consultarRaiz","%s"]}' "$BATCH")
peer chaincode query -C legaltech -n auditanchor -c "$QUERY" > /tmp/root-peer0
CORE_PEER_ADDRESS=peer1.cj.legaltech.local:7051 CORE_PEER_TLS_ROOTCERT_FILE="$PEER1_CA" \
  peer chaincode query -C legaltech -n auditanchor -c "$QUERY" > /tmp/root-peer1
cmp /tmp/root-peer0 /tmp/root-peer1
echo 'PASS: both peers committed and return the identical immutable root'
if peer chaincode invoke -C legaltech -n auditanchor -c "$ARGS" -o fabric-orderer:7050 --clientauth --certfile "$CORE_PEER_TLS_CLIENTCERT_FILE" --keyfile "$CORE_PEER_TLS_CLIENTKEY_FILE" --tls --cafile "$ORDERER_CA" > /tmp/duplicate-result 2>&1; then
  echo 'FAIL: duplicate batch accepted'
  exit 1
fi
grep -q BATCH_ALREADY_EXISTS /tmp/duplicate-result
echo 'PASS: duplicate batch explicitly rejected by chaincode'
