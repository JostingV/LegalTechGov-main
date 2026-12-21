#!/bin/sh
# Inicia el puente HTTPS del gateway de Fabric.
exec java -Xmx256m -cp 'classes:lib/*' ec.legaltechgov.AnchorGateway
