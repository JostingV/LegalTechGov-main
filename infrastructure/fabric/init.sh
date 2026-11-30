#!/usr/bin/env bash
set -euo pipefail
if [ ! -f /network/channel.block ]; then
  cryptogen generate --config=/config/crypto-config.yaml --output=/network/crypto
  FABRIC_CFG_PATH=/config configtxgen -profile LegalTechChannel -channelID legaltech -outputBlock /network/channel.block
fi
for n in 0 1; do
  cp -a /network/crypto/peerOrganizations/cj.legaltech.local/peers/peer${n}.cj.legaltech.local/. /peer${n}/
done
cp -a /network/crypto/ordererOrganizations/orderer.legaltech.local/orderers/orderer.orderer.legaltech.local/. /orderer/
cp -a /network/crypto/peerOrganizations/cj.legaltech.local/users/User1@cj.legaltech.local/msp /gateway/
cp /peer0/tls/ca.crt /gateway/peer-ca.crt
cp -a /network/crypto/peerOrganizations/cj.legaltech.local/users/User1@cj.legaltech.local/tls /gateway/
cp /peer0/tls/ca.crt /orderer/tls/cj-ca.crt
chmod -R a+rX /peer0 /peer1 /orderer /gateway
