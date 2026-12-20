<!-- GENERADO desde cogep_kb.json · kb_hash=848714513d96aa30bdd8f35844d942b3 · NO EDITAR A MANO -->

# Requisitos y términos legales por acto (COGEP)

## `act_calificacion` — Calificación de la demanda
- [ERROR] Examen de los requisitos legales generales (Art. 142) y especiales de la demanda (Art. 146)
- [ERROR] Decisión expresa: admite a trámite, ordena completar/aclarar (3 días) o inadmite (Arts. 146-147)
- [ADVERTENCIA] Orden de citar al demandado en la forma prevista (Arts. 291 / 53)

## `act_inadmision` — Inadmisión de la demanda
- [ERROR] Expresión de los fundamentos de la inadmisión (incompetencia o indebida acumulación) (Art. 147)

## `act_citacion` — Citación al demandado
- [ERROR] Entrega del contenido de la demanda y providencias recaídas (Arts. 53-54)
- [ERROR] Modalidad legal: personal, por boletas o por medios de comunicación (Arts. 54-56)
- [ADVERTENCIA] Razón sentada por el citador/secretario con lugar, día y hora (Art. 54)

## `act_contestacion` — Contestación a la demanda
- [ERROR] Pronunciamiento expreso sobre cada pretensión y hecho de la demanda (Art. 151)
- [ADVERTENCIA] Deducción de todas las excepciones (previas o de fondo) (Art. 153)
- [ERROR] Anuncio de todos los medios de prueba (Arts. 152 / 159)

## `act_pago` — Mandamiento / término de pago (monitorio)
- [ERROR] Concesión del término de quince días para el pago y orden de citación (Art. 358)

## `act_oposicion` — Oposición (monitorio / ejecutivo)
- [ERROR] Oposición debidamente fundamentada (Art. 354)

## `act_convocatoria` — Convocatoria a audiencia
- [ERROR] Señalamiento de día y hora dentro del término legal (Arts. 292 / 333.4)

## `act_audiencia` — Audiencia (única / preliminar / juicio)
- [ERROR] Instalación con identificación del juzgador y constatación de presencia de las partes (Art. 79)
- [ADVERTENCIA] Desarrollo de fases: saneamiento, fijación de puntos en debate, conciliación, prueba y alegatos (Art. 333.4)
- [ERROR] Pronunciamiento de la decisión en forma oral al finalizar (Art. 93)

## `act_sentencia` — Sentencia escrita motivada
- [ERROR] Mención del juzgador / órgano que la pronuncia (Art. 95.1)
- [ERROR] Identificación de las partes procesales (actor y demandado) (Art. 95.3)
- [ERROR] Fecha y lugar de emisión de la sentencia (Art. 95.2 / 90.2)
- [ERROR] Enunciación de los hechos de la demanda y la defensa, y relación de hechos probados (Art. 95.4 y 95.6)
- [ERROR] Decisión expresa sobre las excepciones presentadas (Art. 95.5)
- [ERROR] Congruencia: resuelve clara y precisamente todos los puntos litigiosos (Art. 92)
- [ADVERTENCIA] Pronunciamiento sobre indemnizaciones, intereses y costas (Art. 95.9 / 94.3)
- [ERROR] Motivación: enunciación de normas/principios y explicación de su pertinencia (Art. 89)
- [ADVERTENCIA] Valoración de la prueba conforme a la sana crítica (Arts. 89 / 164)
- [ERROR] Parte resolutiva: decisión clara sobre las pretensiones (Art. 95.7)
- [ADVERTENCIA] Firma del juzgador que la dictó (Art. 95)

## `act_apelacion` — Recurso de apelación
- [ERROR] Fundamentación debida del recurso (agravios) (Art. 257)
- [ADVERTENCIA] Verificación de procedencia y efecto del recurso (Arts. 256 / 261)

## `act_mandamiento` — Mandamiento de ejecución
- [ERROR] Identificación precisa de la o del ejecutado (Art. 372.1)
- [ERROR] Determinación de la obligación y orden de pago/cumplimiento en 5 días (Art. 372)
- [ADVERTENCIA] Prevención de ejecución forzosa (embargo) por incumplimiento (Arts. 375 ss.)

## `act_notificacion` — Notificación de providencias
- [ADVERTENCIA] Constancia de notificación a las partes dentro de 24 horas (Art. 65)

## Términos entre actos (reglas del razonador)
- R_CALIF: act_recepcion → act_calificacion · 5 días de término (Art. 146) · procedimientos: SUMARIO, ORDINARIO, MONITORIO, EJECUTIVO, VOLUNTARIO, EJECUCION
- R_CIT: act_calificacion → act_citacion · 30 días de término (Arts. 53-64) · procedimientos: SUMARIO, ORDINARIO, MONITORIO, EJECUTIVO
- R_SUM_CONTEST: act_citacion → act_contestacion · 15 días de término (Art. 333.3) · procedimientos: SUMARIO
- R_SUM_AUD: act_contestacion → act_audiencia · 30 días de término (Art. 333.4) · procedimientos: SUMARIO
- R_ORD_CONTEST: act_citacion → act_contestacion · 30 días de término (Art. 291) · procedimientos: ORDINARIO
- R_ORD_AUDPREL: act_contestacion → act_audiencia · 23 días de término (Art. 292) · procedimientos: ORDINARIO
- R_MON_PAGO: act_citacion → act_pago · 15 días de término (Art. 358) · procedimientos: MONITORIO
- R_MON_AUD: act_oposicion → act_audiencia · 20 días de término (Art. 354) · procedimientos: MONITORIO
- R_SENTENCIA: act_audiencia → act_sentencia · 10 días de término (Art. 93) · procedimientos: SUMARIO, ORDINARIO, MONITORIO, EJECUTIVO, VOLUNTARIO
- R_APELAR: act_sentencia → act_apelacion · 10 días de término (Art. 257) · procedimientos: SUMARIO, ORDINARIO, MONITORIO, EJECUTIVO
- R_EJE_MANDAMIENTO: act_mandamiento → act_embargo · 5 días de término (Art. 372) · procedimientos: EJECUCION, SUMARIO, ORDINARIO, EJECUTIVO