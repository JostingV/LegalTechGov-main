#!/bin/sh
set -eu
nginx -c /config/nginx.conf
trap 'nginx -c /config/nginx.conf -s quit; exit 0' TERM INT
previous=''
while true; do
  current=$(sha256sum /identity/service.crt /identity/service.key /identity/crl.pem)
  if [ "$current" != "$previous" ]; then
    nginx -c /config/nginx.conf -t
    nginx -c /config/nginx.conf -s reload
    previous=$current
  fi
  sleep 5 & wait $!
done
