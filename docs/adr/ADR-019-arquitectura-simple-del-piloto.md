# ADR-019 — Arquitectura simple del piloto

- **Estado:** aceptado e implementado.
- **Fecha:** 2026-12-20.
- **Reemplaza:** [ADR-015](ADR-015-arquitectura-del-piloto.md), [ADR-016](ADR-016-blockchain-fabric-piloto.md), [ADR-017](ADR-017-zero-trust-piloto-local.md) y [ADR-018](ADR-018-workflows-opendata-piloto.md).
- **Guía:** [ARQUITECTURA_PILOTO.md](../ARQUITECTURA_PILOTO.md).

## Contexto

El piloto anterior se desplegaba en unos 15 contenedores:

- dos Keycloak con mTLS, un proxy de borde y un gestor de certificados con listas de revocación;
- un testigo independiente y Besu además de Fabric;
- un trabajador con cola durable.

Usaba nueve roles y 18 tablas repartidas en 5 esquemas. Era difícil de explicar
y de operar en un equipo local, y gran parte de su complejidad no aportaba a
demostrar los conceptos que pide el Plan TIC.

## Decisión

Se reconstruye el piloto alrededor de una base mínima que cumpla cada concepto
y se pueda demostrar en vivo.

| Pilar | Base adoptada |
|---|---|
| Zero Trust | **1 Keycloak**, **2 roles** (juez, administrador), puerta que verifica el token en cada petición, política de denegación por defecto con asignación de causas y bitácora encadenada por hash cuyo último hash se ancla en Fabric. TLS en todas las conexiones con una CA local. |
| Blockchain | **Fabric mínimo según S7**: 1 canal, 2 pares, 1 orderer Raft, chaincode `registrarRaiz`/`consultarRaiz` y cliente Java oficial. En la cadena solo viaja la raíz Merkle (RFC 9162). Fuera de la cadena: JCS (RFC 8785), sal de 32 bytes y SHA-256. |
| Workflow | 6 agentes deterministas proponen; el juez confirma, corrige o rechaza (corregir y rechazar exigen justificación). Cada paso se registra en la blockchain. Ejecución síncrona, sin cola. |
| Open Data | Agregados de evaluaciones revisadas, supresión de grupos de menos de 3 causas, catálogo DCAT con CSV/JSON y huella de cada versión anclada. |
| Datos | **Un esquema, 7 tablas**: causas, asignaciones, bitacora_accesos, evaluaciones, registros, lotes, datasets. |

Se despliega con un único `docker-compose.yml`. Se empezó con una base de datos
y un ledger nuevos. Las causas y los PDF en disco no cambian. Los volúmenes del
piloto anterior no se borraron.

## Qué se retiró y por qué

| Retirado | Motivo |
|---|---|
| Segundo Keycloak, mTLS entre servicios, CRL, proxy de borde | La alta disponibilidad y la PKI institucional no son el concepto que se demuestra. TLS y la verificación del token en cada petición sí se mantienen. |
| Besu, testigo independiente, supresión y pruebas portables | S7 pide Fabric. El testigo y la exportación portable se pueden añadir sin cambiar la base. |
| Trabajador y cola durable | Una evaluación tarda segundos. Un hilo de la app cierra y ancla lotes cada 15 s, y si Fabric falla el lote queda pendiente y se reintenta. |
| Siete de los nueve roles | Dos roles bastan para mostrar el mínimo privilegio y la separación entre contenido judicial y administración. |

## Consecuencias

- El piloto se explica con un diagrama, dos roles y siete tablas.
- Se pierden la alta disponibilidad de identidad, el testigo independiente y la
  revocación de certificados. Quedan como trabajo futuro para un despliegue
  institucional.
- Las ADR 015–018 y los documentos de `docs/historico` describen la versión
  anterior y se conservan como registro.
