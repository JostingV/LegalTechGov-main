# Semana 9 — Integración de los módulos (Plan TIC)

**Resultado esperado del Plan:** sistema piloto integrado.
**Decisión arquitectónica:** [ADR-015](adr/ADR-015-arquitectura-del-piloto.md).

## 1. Qué se integró

| Capacidad del Plan | Implementación | Dónde |
|---|---|---|
| Zero Trust | Keycloak OIDC (Authorization Code + PKCE, RS256/JWKS) mediante un BFF: el navegador nunca recibe tokens. Denegación por defecto en `/api/*`. Autorización por rol y por **causa asignada**. Separación de funciones. CSRF por origen. Auditoría hash-encadenada | `backend/pilot/security/`, `infrastructure/keycloak/` |
| Workflows multiagente | Orquestador determinista con 5 agentes de pasos fijos: ingesta → mapeo de actos → reglas COGEP → explicación XAI → registro de integridad. Revisión humana obligatoria ante alertas | `backend/pilot/workflow/` |
| XAI | Cada resultado incluye regla, norma, hechos, cálculo y referencias a las actuaciones, más hashes de entrada y de conocimiento. Mismo input y conocimiento ⇒ mismo `result_hash` | `backend/pilot/workflow/agents.py` |
| Blockchain | Registro off-chain con sal, lotes Merkle (RFC 6962) y anclaje de la raíz en **Hyperledger Besu (QBFT)** mediante el contrato `AuditAnchor`. La verificación se hace contra la raíz leída **de la cadena**. Si la red cae, el lote queda `ANCHOR_PENDING` y se reintenta | `backend/pilot/integrity/`, `infrastructure/besu/` |
| Expediente (capa anticorrupción) | Lectura de solo lectura, seudónimo HMAC de la causa, eliminación de `Login` y huella Merkle de las actuaciones para detectar alteraciones | `backend/pilot/expediente/` |
| Contenedores | 5 contenedores: `app`, `worker`, `postgres`, `keycloak` y `besu`. La imagen no corre como root, no incluye Node.js y su sistema de archivos es de solo lectura | `docker-compose.yml`, `backend/Dockerfile` |
| Open Data | Sigue la vista pseudonimizada heredada. **El catálogo DCAT y la aprobación humana quedan para la semana 10** | — |
| IA RAG/PLN | **Semana 10:** recuperación de artículos del COGEP y extracción con cita | — |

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

- **Semana 10:** RAG con los artículos del COGEP; catálogo DCAT con aprobación humana; casos de uso funcionales documentados; dataset sintético para el repositorio.
- **Semana 11:** ZAP baseline, Bandit, pip-audit, Trivy; pruebas de rendimiento (p95); pruebas de caída (Besu detenido → `ANCHOR_PENDING` → recuperación); gold standard con un experto.
- **Semana 12:** correcciones, documentación final y ensayo de la demostración.
