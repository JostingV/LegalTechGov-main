# Semana 9 — Integración de los módulos (Plan TIC)

> Actualización 2026-11-25: consultar [Zero Trust](ZERO_TRUST_IMPLEMENTACION.md) y [ADR-017](../adr/ADR-017-zero-trust-piloto-local.md) para el despliegue vigente. El portal usa `https://localhost:8443`, Keycloak `https://localhost:8444` y las contraseñas de demostración se generan en `storage/security/demo-users.json` (privado, fuera de Git). Las cifras y limitaciones de la semana 9 que aparecen abajo describen el hito original; la evidencia actual está en `docs/evidencias/ZERO_TRUST_VALIDACION.json`.

**Resultado esperado del Plan:** sistema piloto integrado.
**Decisión arquitectónica:** [ADR-015](../adr/ADR-015-arquitectura-del-piloto.md), actualizada para Blockchain por [ADR-016](../adr/ADR-016-blockchain-fabric-piloto.md).

## 1. Qué se integró

| Capacidad del Plan | Implementación | Dónde |
|---|---|---|
| Zero Trust | Keycloak OIDC (Authorization Code + PKCE, RS256/JWKS) mediante un BFF: el navegador nunca recibe tokens. Denegación por defecto en `/api/*`. Autorización por rol y por **causa asignada**. Separación de funciones. CSRF por origen. Auditoría hash-encadenada | `backend/pilot/security/`, `infrastructure/keycloak/` |
| Workflows multiagente | Orquestador determinista con 7 agentes de pasos fijos, incluida evidencia documental y recuperación normativa. Revisión humana obligatoria ante alertas | `backend/pilot/workflow/` |
| XAI | Cada resultado incluye regla, norma, hechos, cálculo y referencias a las actuaciones, más hashes de entrada y de conocimiento. Mismo input y conocimiento ⇒ mismo `result_hash` | `backend/pilot/workflow/agents.py` |
| Blockchain | Registros JCS con sal de 32 bytes, lotes y pruebas Merkle persistidos; nuevos anclajes en **Fabric**, dos pares y un orderer Raft, Gateway Java y testigo HTTPS local. Verificación contra la cadena, reintentos, supresión autorizada y compatibilidad con Besu histórico. Alcance y aceptación externa en [BLOCKCHAIN_IMPLEMENTACION.md](BLOCKCHAIN_IMPLEMENTACION.md) | `backend/pilot/integrity/`, `infrastructure/fabric/`, `infrastructure/witness/` |
| Expediente (capa anticorrupción) | Lectura de solo lectura, seudónimo HMAC de la causa, eliminación de `Login` y huella Merkle de las actuaciones para detectar alteraciones | `backend/pilot/expediente/` |
| Contenedores | Aplicación, trabajador, PostgreSQL, Keycloak, Besu histórico y plataforma Fabric/testigo. La aplicación Python corre sin privilegios; Java y Node se ejecutan en servicios separados | `docker-compose.yml`, `compose.blockchain.yml`, `backend/Dockerfile` |
| Open Data | Sigue la vista pseudonimizada heredada. **El catálogo DCAT y la aprobación humana quedan para la semana 10** | — |
| IA RAG/PLN y XAI | Recuperación de artículos del COGEP (BM25), extracción documental con página y fragmento verificados, explicación por regla con contrafactual y confianza. Ver [XAI_IMPLEMENTACION.md](../XAI_IMPLEMENTACION.md) | `backend/pilot/xai/` |

## 2. Cómo ejecutar

```powershell
Copy-Item .env.example .env        # y reemplazar todos los valores (ver comentarios)
docker compose up -d --build
```

- Portal del módulo 06: `http://localhost:8082/pages/workflow.html`. Use el puerto definido en `LTG_PORT` dentro de `.env`.
- Consola de Keycloak: `http://localhost:8180` (administrador definido en `.env`).
- Usuarios de prueba: están en `infrastructure/keycloak/realm-legaltechgov.json`, **solo para el entorno local**.

| Usuario | Rol | Puede |
|---|---|---|
| `juez.demo` | judicial-user | Ver y evaluar sus 12 causas del proceso 141 |
| `revisor.demo` | reviewer | Revisar (confirmar, corregir o rechazar) las evaluaciones de esas causas; anclar |
| `investigador.demo` | researcher | Ver y evaluar todas las causas; usar las vistas de investigación |
| `aprobador.opendata` | opendata-reviewer, knowledge-approver | Aprobar datasets (semana 10); modificar reglas y feriados |
| `auditor.demo` | security-auditor | Leer y verificar la auditoría; verificar y anclar evidencia |

## 3. Evidencia de pruebas

**Actualización Blockchain del 2026-11-24:** la batería reproducible es `python backend/tests/run_blockchain_acceptance.py`. Sus resultados y mediciones están en [evidencias/BLOCKCHAIN_VALIDACION.json](evidencias/BLOCKCHAIN_VALIDACION.json). Incluye la caída y recuperación de Fabric y del testigo, pruebas de ambos pares, permisos y supresión sintética. La evidencia de noviembre 16 que sigue corresponde al estado inicial del piloto.

```powershell
# Unitarias (19): Merkle, política, saneamiento, orquestador
docker compose run --rm --no-deps -v ./backend/tests:/app/tests:ro app python -m unittest discover -s tests -v
# De punta a punta (33), con el stack levantado
python backend/tests/e2e_pilot.py
```

Resultado obtenido el 2026-11-16: **19/19** unitarias y **33/33** de punta a punta. Además se verificó a mano:

1. Se alteró el `payload` de un registro directamente en PostgreSQL y la verificación devolvió `TAMPERED`; al restaurarlo, devolvió `VERIFIED`.
2. Se hizo el recorrido en el navegador: inicio de sesión con Keycloak → elegir causa → evaluar con agentes → anclaje automático por el trabajador → `VERIFIED` contra la cadena y expediente `INTEGRO`.

## 4. Cambios de seguridad sobre el sistema heredado

- **Retirado:** `POST /api/security/demo-token` permitía autoemitir cualquier rol, incluido `admin`. Ahora responde `410`.
- **Denegación por defecto:** antes, las rutas no listadas (por ejemplo, la que modifica las reglas del COGEP) quedaban anónimas incluso en modo `enforce`.
- **Autorización por causa** también para causas enviadas en el cuerpo de la solicitud (chat, análisis documental). El listado `/api/expedientes` se filtra por asignación.
- **Los expedientes reales no se versionan** (`.gitignore`) y el campo `Login` se elimina antes de responder.
- **Secretos sin valores por defecto:** el servicio no arranca sin ellos. Se eliminaron CORS `*` y la verificación TLS desactivada del scraper.
- **Límite de tamaño** en la carga de documentos. Los mensajes de error ya no exponen detalles internos.

## 5. Pendiente (semanas 10–12)

- **Semana 10:** catálogo DCAT con aprobación humana; casos de uso funcionales documentados; dataset sintético para el repositorio. La recuperación normativa BM25 ya está integrada en XAI.
- **Semana 11:** ZAP baseline, Bandit, pip-audit, Trivy; ampliar las mediciones de carga; gold standard con un experto. La prueba local de caída y recuperación de Fabric/testigo y una muestra pequeña de tiempos ya tienen ejecución reproducible.
- **Semana 12:** correcciones, documentación final y ensayo de la demostración.
