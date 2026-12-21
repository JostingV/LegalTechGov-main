#!/usr/bin/env bash
set -euo pipefail
export CORE_PEER_TLS_ENABLED=true CORE_PEER_LOCALMSPID=CJMSP
export CORE_PEER_MSPCONFIGPATH=/network/crypto/peerOrganizations/cj.legaltech.local/users/Admin@cj.legaltech.local/msp
export CORE_PEER_TLS_ROOTCERT_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/peers/peer0.cj.legaltech.local/tls/ca.crt
export CORE_PEER_TLS_CLIENTAUTHREQUIRED=true
export CORE_PEER_TLS_CLIENTCERT_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/users/Admin@cj.legaltech.local/tls/client.crt
export CORE_PEER_TLS_CLIENTKEY_FILE=/network/crypto/peerOrganizations/cj.legaltech.local/users/Admin@cj.legaltech.local/tls/client.key
ORDERER_TLS=/network/crypto/ordererOrganizations/orderer.legaltech.local/orderers/orderer.orderer.legaltech.local/tls
retry() { for attempt in $(seq 1 40); do if "$@"; then return 0; fi; sleep 2; done; return 1; }
if ! osnadmin channel list -c legaltech -o fabric-orderer:7053 --ca-file "$ORDERER_TLS/ca.crt" --client-cert "$ORDERER_TLS/server.crt" --client-key "$ORDERER_TLS/server.key" | grep -q '"name": "legaltech"'; then
  retry osnadmin channel join --channelID legaltech --config-block /network/channel.block -o fabric-orderer:7053 --ca-file "$ORDERER_TLS/ca.crt" --client-cert "$ORDERER_TLS/server.crt" --client-key "$ORDERER_TLS/server.key"
fi
for n in 0 1; do
  export CORE_PEER_ADDRESS=peer${n}.cj.legaltech.local:7051
  ensure_channel() { peer channel getinfo -c legaltech || peer channel join -b /network/channel.block; }
  retry ensure_channel
done
if [ ! -f /network/anchor.tar.gz ]; then
  mkdir -p /network/package
  cp /certs/chaincode/connection.json /network/package/connection.json
  printf '%s' '{"type":"ccaas","label":"auditanchor_2"}' > /network/package/metadata.json
  tar -C /network/package -czf /network/package/code.tar.gz connection.json
  tar -C /network/package -czf /network/anchor.tar.gz metadata.json code.tar.gz
fi
PACKAGE_ID=$(peer lifecycle chaincode calculatepackageid /network/anchor.tar.gz)
printf '%s' "$PACKAGE_ID" > /network/package-id
chmod a+r /network/package-id
cp /network/package-id /package/package-id
for n in 0 1; do
  export CORE_PEER_ADDRESS=peer${n}.cj.legaltech.local:7051
  if ! peer lifecycle chaincode queryinstalled | grep -Fq "$PACKAGE_ID"; then
    retry peer lifecycle chaincode install /network/anchor.tar.gz
  fi
done
export CORE_PEER_ADDRESS=peer0.cj.legaltech.local:7051
if ! peer lifecycle chaincode querycommitted -C legaltech -n auditanchor; then
  retry peer lifecycle chaincode approveformyorg -o fabric-orderer:7050 --clientauth --certfile "$CORE_PEER_TLS_CLIENTCERT_FILE" --keyfile "$CORE_PEER_TLS_CLIENTKEY_FILE" --tls --cafile "$ORDERER_TLS/ca.crt" -C legaltech -n auditanchor -v 2.0 --package-id "$PACKAGE_ID" --sequence 1
  retry peer lifecycle chaincode commit -o fabric-orderer:7050 --clientauth --certfile "$CORE_PEER_TLS_CLIENTCERT_FILE" --keyfile "$CORE_PEER_TLS_CLIENTKEY_FILE" --tls --cafile "$ORDERER_TLS/ca.crt" -C legaltech -n auditanchor -v 2.0 --sequence 1 --peerAddresses peer0.cj.legaltech.local:7051 --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE" --peerAddresses peer1.cj.legaltech.local:7051 --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE"
fi
touch /network/ready
