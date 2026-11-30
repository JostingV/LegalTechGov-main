#!/bin/sh
set -eu
docker-entrypoint.sh postgres -c ssl=on -c ssl_min_protocol_version=TLSv1.3 \
  -c ssl_cert_file=/identity/service.crt -c ssl_key_file=/identity/service.key \
  -c ssl_ca_file=/identity/ca.crt -c ssl_crl_file=/identity/crl.pem \
  -c hba_file=/config/pg_hba.conf -c ident_file=/config/pg_ident.conf &
server=$!
trap 'kill -TERM "$server"; wait "$server"; exit 0' TERM INT
until pg_isready -U "$POSTGRES_USER" -d legaltechgov >/dev/null 2>&1; do sleep 1; done
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d legaltechgov -f /config/roles.sql
if ! psql -U "$POSTGRES_USER" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='keycloak'" | grep -q 1; then
  createdb -U "$POSTGRES_USER" -O keycloak keycloak
fi
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -c 'REVOKE CONNECT ON DATABASE keycloak FROM PUBLIC; GRANT CONNECT ON DATABASE keycloak TO keycloak;'
previous=''
while kill -0 "$server" 2>/dev/null; do
  current=$(sha256sum /identity/service.crt /identity/crl.pem)
  if [ "$current" != "$previous" ]; then kill -HUP "$server"; previous=$current; fi
  sleep 5 & wait $!
done
wait "$server"
