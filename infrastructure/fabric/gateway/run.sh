#!/bin/sh
set -eu
child=''
trap 'if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi; exit 0' TERM INT
while true; do
  java -Xmx256m -cp 'classes:lib/*' ec.legaltechgov.AnchorGateway &
  child=$!
  previous=$(sha256sum /service-identity/service.p12 /service-identity/crl.pem)
  while kill -0 "$child" 2>/dev/null; do
    sleep 5 & wait $!
    current=$(sha256sum /service-identity/service.p12 /service-identity/crl.pem)
    if [ "$current" != "$previous" ]; then
      kill -TERM "$child";wait "$child" || true;break
    fi
  done
  sleep 1
done
