# ADR-016 Blockchain del piloto con Hyperledger Fabric
- **Estado actual (2026-12-20):** reemplazada por [ADR-019](ADR-019-arquitectura-simple-del-piloto.md). Se conserva como registro histórico; describe una arquitectura que ya no se despliega.

- **Estado:** implementado en el laboratorio.
- **Fecha:** 2026-11-24.
- **Reemplaza:** la elección de Besu para nuevos anclajes de ADR-015. Conserva el resto de su organización modular.

## Contexto

El autor solicitó integrar Blockchain a partir de los documentos complementarios y eligió expresamente Fabric conforme a S7. S7 define un piloto con dos pares, un orderer Raft, un canal, un cliente Java oficial, registros fuera de cadena y un testigo independiente. Besu ya contiene evidencia histórica que debe seguir siendo verificable.

## Decisión

1. Crear nuevos lotes en Fabric 2.5.12, canal `legaltech`, chaincode `auditanchor`. La institución del piloto tiene un MSP de aplicación `CJMSP` y un MSP de ordenamiento `OrdererMSP`; esa separación de funciones no representa dos instituciones independientes.
2. Usar el SDK oficial Fabric Gateway para Java detrás de un puente HTTPS. El puente espera confirmación válida y devuelve transacción y bloque. Las consultas no despliegan contratos ni escriben en el ledger.
3. Ejecutar el chaincode Node como servicio externo con TLS. `registrarRaiz` exige la identidad de anclaje y rechaza claves existentes; `consultarRaiz` permite lectura a miembros del MSP autorizado. Los volúmenes del chaincode no contienen las identidades administrativas.
4. Guardar registros JCS con sal aleatoria de 32 bytes, hash intermedio y hoja Merkle. Guardar lote y pruebas antes de enviar la raíz. Mantener PostgreSQL como bandeja de salida transaccional y reintentos periódicos, sin añadir broker al monolito del piloto.
5. Publicar cuatro metadatos a un testigo HTTPS con almacenamiento propio, token exclusivo y recibos Ed25519. La instalación actual es local y declara esa limitación. Se ofrece configuración externa; la independencia debe acreditarse con el operador real.
6. Verificar contenido y pertenencia a demanda y periódicamente. Mantener trazas de documentos, XAI, revisión humana y auditoría. La supresión autorizada afecta copias locales y conserva el compromiso, con un resultado de pertenencia distinto de la validación del contenido.
7. Conservar Besu y las fórmulas de hash anteriores por versión. Las migraciones son aditivas; el adaptador de verificación se elige por lote. No se reescribe la evidencia previa.

## Consecuencias

La topología y el cliente blockchain del piloto se ajustan a S7. Aumentan los servicios y el costo operativo: ahora se mantienen Python, Java, Node y los nodos Fabric. Un solo orderer no ofrece disponibilidad continua ante su caída, aunque la aplicación conserva los lotes pendientes y se recupera. La política de endoso pertenece a una única institución; dos pares no equivalen a un consorcio independiente.

La aplicación y el trabajador siguen compartiendo base y transacciones. La publicación al testigo es asíncrona. Las pruebas locales acreditan funcionamiento, integridad y recuperación; el despliegue del testigo por otra entidad, sus credenciales y los plazos institucionales de retención permanecen como condiciones de aceptación externa.

La evidencia, los comandos y la matriz detallada están en [BLOCKCHAIN_IMPLEMENTACION.md](../historico/BLOCKCHAIN_IMPLEMENTACION.md).
