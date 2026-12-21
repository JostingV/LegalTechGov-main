"""Catálogo declarativo de opciones procesales del harness.

Cada actividad del flujo BPMN (por su nombre) pertenece a una familia procesal que declara:
su base normativa (artículos del COGEP verificados contra el texto oficial), si es una
decisión que hace avanzar la causa o un trámite, las precondiciones que la habilitan
(con el artículo que las exige), los indicios documentales que la respaldan y la plantilla
con que se redacta. Las familias se evalúan en orden: gana la primera cuyo patrón coincide.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache

from .dates import fold

# Resoluciones que ponen fin a la instancia (habilitan la ejecutoria).
FINAL_FAMILIES = {"sentencia_aceptar", "sentencia_negar", "sentencia", "conciliacion", "abandono_245", "abandono_87",
                  "inadmision", "desistimiento", "transaccion", "allanamiento", "archivo_no_completar", "retiro", "mediacion"}
EXECUTION_FAMILIES = {"inicio_ejecucion", "perito_ejecucion", "mandamiento", "incumplimiento_mandamiento",
                      "oposicion_ejecucion", "avaluo", "audiencia_ejecucion", "remate", "conclusion_ejecucion"}

FIN_LABEL = "FIN DEL PROCESO"

FAMILIES: list[dict] = [
    # Evento FIN del BPMN: auto que declara concluido el proceso y ordena su archivo.
    {"id": "fin", "patron": r"^fin del proceso$", "nombre": "Conclusión del proceso y archivo",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": [], "requiere": [],
     "senales": ["archivo"], "plantilla": "cierre"},
    {"id": "ejecutoria_superior", "patron": r"ejecutoria del superior", "nombre": "Recepción del proceso con ejecutoria del superior",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 99", "Art. 101"],
     "requiere": ["apelacion", "sin_ejecutoria"], "senales": ["ejecutoria"], "plantilla": "generica"},
    {"id": "ejecutoria", "patron": r"\bejecutoria\b", "nombre": "Ejecutoria de la resolución",
     "tipo": "RAZON", "emisor": "secretario", "decisiva": True, "articulos": ["Art. 99", "Art. 257", "Art. 101"],
     "requiere": ["resolucion_final", "sin_apelacion", "plazo_apelacion_vencido", "sin_ejecutoria"], "senales": ["ejecutoria"],
     "plantilla": "razon_ejecutoria"},
    {"id": "inicio_ejecucion", "patron": r"inicio de ejecucion", "nombre": "Inicio de la ejecución",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 362", "Art. 363", "Art. 371"],
     "requiere": ["titulo_ejecucion", "no_ejecucion_iniciada"], "senales": ["inicio_ejecucion", "ejecutoria"],
     "plantilla": "inicio_ejecucion"},
    {"id": "perito_ejecucion", "patron": r"^nombramiento de perito", "nombre": "Designación de perito liquidador",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 371"],
     "requiere": ["titulo_ejecucion", "obligacion_dineraria"], "senales": ["perito"], "plantilla": "perito"},
    {"id": "mandamiento", "patron": r"^mandamiento de ejecucion", "nombre": "Mandamiento de ejecución",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 372"],
     "requiere": ["ejecucion_iniciada"], "senales": ["mandamiento"], "plantilla": "mandamiento"},
    {"id": "incumplimiento_mandamiento", "patron": r"incumplimiento de mandamiento", "nombre": "Incumplimiento del mandamiento",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 375"],
     "requiere": ["mandamiento"], "senales": ["mandamiento"], "plantilla": "generica"},
    {"id": "oposicion_ejecucion", "patron": r"admision a la oposicion", "nombre": "Oposición a la ejecución",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 373"],
     "requiere": ["mandamiento"], "senales": [], "plantilla": "generica"},
    {"id": "avaluo", "patron": r"avaluo|retasa", "nombre": "Avalúo de bienes", "tipo": "AUTO DE SUSTANCIACION",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 405"], "requiere": ["mandamiento"], "senales": [],
     "plantilla": "generica"},
    {"id": "audiencia_ejecucion", "patron": r"audiencia de ejecucion|audiencia  de ejecucion", "nombre": "Audiencia de ejecución",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 375", "Art. 393"],
     "requiere": ["mandamiento"], "senales": ["convocatoria"], "plantilla": "generica"},
    {"id": "remate", "patron": r"remate|postura|postor|adjudicacion", "nombre": "Remate", "tipo": "AUTO DE SUSTANCIACION",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 402", "Art. 403"], "requiere": ["mandamiento"],
     "senales": [], "plantilla": "generica"},
    {"id": "conclusion_ejecucion", "patron": r"conclusion de la ejecucion", "nombre": "Conclusión de la ejecución y archivo",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 395"],
     "requiere": ["mandamiento"], "senales": ["archivo"], "plantilla": "generica"},
    {"id": "abandono_245", "patron": r"abandono por falta de impulso", "nombre": "Abandono por falta de impulso procesal",
     "tipo": "AUTO INTERLOCUTORIO", "emisor": "juez", "decisiva": True, "articulos": ["Art. 245", "Art. 246", "Art. 248"],
     "requiere": ["inactividad_seis_meses", "abandono_procedente", "sin_resolucion_final"], "senales": ["abandono", "archivo"],
     "indicios": [r"han\s+transcurrido\s+(?:mas|m[aá]s)\s+de\s+(?:6|seis)\s+meses", r"sin\s+que\s+la\s+parte\s+actora\s+haya\s+presentado"],
     "plantilla": "abandono_245"},
    {"id": "abandono_87", "patron": r"abandono por falta de comparecencia", "nombre": "Abandono por inasistencia del actor",
     "tipo": "AUTO INTERLOCUTORIO", "emisor": "juez", "decisiva": True, "articulos": ["Art. 87"],
     "requiere": ["convocatoria", "sin_resolucion_final"], "senales": ["abandono"],
     "indicios": [r"no\s+(?:ha\s+)?comparec\w*\s+(?:la\s+)?(?:parte\s+)?actor", r"inasistencia\s+de\s+la\s+parte\s+actora"],
     "plantilla": "generica"},
    {"id": "archivo_no_completar", "patron": r"archivo por no completar", "nombre": "Archivo por no completar la demanda",
     "tipo": "AUTO INTERLOCUTORIO", "emisor": "juez", "decisiva": True, "articulos": ["Art. 146"],
     "requiere": ["completar_ordenado"], "senales": ["archivo"], "plantilla": "generica"},
    {"id": "archivo_general", "patron": r"archivo general|envio del proceso al archivo", "nombre": "Envío al archivo general",
     "tipo": "RAZON", "emisor": "secretario", "decisiva": True, "articulos": ["Art. 99"],
     "requiere": ["resolucion_final", "ejecutoriada"], "senales": ["archivo", "remision"], "plantilla": "generica"},
    {"id": "sentencia_aceptar", "patron": r"^aceptar demanda", "nombre": "Sentencia que acepta la demanda",
     "tipo": "RESOLUCION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 89", "Art. 90", "Art. 93", "Art. 95"],
     "requiere": ["audiencia", "sin_resolucion_final"], "senales": ["con_lugar"],
     "indicios": [r"con\s+lugar", r"acept\w+\s+(?:parcialmente\s+)?la\s+demanda"], "plantilla": "sentencia"},
    {"id": "sentencia_negar", "patron": r"^negar demanda", "nombre": "Sentencia que niega la demanda",
     "tipo": "RESOLUCION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 89", "Art. 90", "Art. 93", "Art. 95"],
     "requiere": ["audiencia", "sin_resolucion_final"], "senales": ["sin_lugar"],
     "indicios": [r"sin\s+lugar", r"rechaz\w+\s+la\s+demanda"], "plantilla": "sentencia"},
    {"id": "sentencia", "patron": r"^sentencia", "nombre": "Sentencia", "tipo": "RESOLUCION", "emisor": "juez",
     "decisiva": True, "articulos": ["Art. 89", "Art. 90", "Art. 93", "Art. 95"], "requiere": ["audiencia", "sin_resolucion_final"],
     "senales": [], "plantilla": "sentencia"},
    {"id": "conciliacion", "patron": r"conciliacion (?:total|parcial)|aprobacion del acuerdo de conciliacion", "nombre": "Aprobación de la conciliación",
     "tipo": "RESOLUCION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 233", "Art. 234"],
     "requiere": ["sin_resolucion_final"], "senales": ["conciliacion"],
     "indicios": [r"acuerdo\s+conciliatorio|(?:llegaron|arriban|arribaron)\s+a\s+un\s+acuerdo|aprueb\w*\s+(?:dicho|el)\s+acuerdo|conciliacion\s+total\s+si\b"],
     "plantilla": "conciliacion"},
    {"id": "acta_audiencia", "patron": r"^acta de audiencia unica", "nombre": "Audiencia única", "tipo": "ACTA",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 79", "Art. 333"], "requiere": ["convocatoria", "sin_audiencia", "sin_resolucion_final"],
     "senales": [], "plantilla": "acta_resumen"},
    # Antes que «convocatoria»: sus etiquetas también contienen «convocatoria audiencia unica».
    {"id": "calificacion_contestacion", "patron": r"calificacion (?:a |de )?(?:la )?contestacion", "nombre": "Calificación de la contestación",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 151", "Art. 333"],
     "requiere": ["citacion", "contestacion_presentada", "sin_resolucion_final"], "senales": ["convocatoria"],
     "plantilla": "calificacion_contestacion"},
    {"id": "convocatoria_sin_contestacion", "patron": r"convocatoria .*falta de contestacion",
     "nombre": "Convocatoria a audiencia única por falta de contestación", "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez",
     "decisiva": True, "articulos": ["Art. 157", "Art. 333"], "requiere": ["citacion", "sin_contestacion", "sin_resolucion_final"],
     "senales": ["convocatoria"], "plantilla": "convocatoria_sin_contestacion"},
    {"id": "convocatoria", "patron": r"convocatoria (?:a )?audiencia unica", "nombre": "Convocatoria a audiencia única",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 333"],
     "requiere": ["citacion", "sin_resolucion_final"], "senales": ["convocatoria"], "plantilla": "convocatoria"},
    {"id": "completar_contestacion", "patron": r"(?:completar|aclarar) y/o (?:aclarar|completar) la contestacion",
     "nombre": "Completar la contestación", "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True,
     "articulos": ["Art. 151"], "requiere": ["citacion", "sin_resolucion_final"], "senales": [], "plantilla": "generica"},
    {"id": "nulidad", "patron": r"nulidad", "nombre": "Nulidad procesal", "tipo": "AUTO INTERLOCUTORIO", "emisor": "juez",
     "decisiva": True, "articulos": ["Art. 107", "Art. 108"], "requiere": [], "senales": [], "plantilla": "generica"},
    {"id": "citacion", "patron": r"^citacion (?:realizada|por )|^citacion telematica realizada|^citacion personal", "nombre": "Citación al demandado", "tipo": "RAZON",
     "emisor": "secretario", "decisiva": True, "articulos": ["Art. 53", "Art. 54"],
     "requiere": ["calificacion", "acta_citacion_realizada", "sin_resolucion_final"],
     "senales": ["citacion"], "plantilla": "razon_citacion"},
    {"id": "citacion_fallida", "patron": r"citacion (?:telematica )?no realizada|imposibilidad de citacion|citacion nueva direccion",
     "nombre": "Citación no realizada", "tipo": "RAZON", "emisor": "secretario", "decisiva": True,
     "articulos": ["Art. 53", "Art. 56"], "requiere": ["calificacion", "acta_citacion_fallida", "sin_resolucion_final"],
     "senales": ["citacion"], "plantilla": "razon_citacion_fallida"},
    {"id": "calificacion", "patron": r"calificacion de solicitud", "nombre": "Calificación de la demanda",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 146"], "requiere": ["sin_resolucion_final"],
     "senales": ["citacion"], "plantilla": "generica"},
    {"id": "completar_demanda", "patron": r"completar y/o aclarar la solicitud", "nombre": "Completar la demanda",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 146"], "requiere": ["sin_resolucion_final"],
     "senales": [], "plantilla": "generica"},
    {"id": "inadmision", "patron": r"inadmision", "nombre": "Inadmisión de la demanda", "tipo": "AUTO INTERLOCUTORIO",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 147"], "requiere": ["sin_resolucion_final"], "senales": ["archivo"],
     "plantilla": "generica"},
    {"id": "retiro", "patron": r"retiro de la demanda", "nombre": "Retiro de la demanda", "tipo": "AUTO INTERLOCUTORIO",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 236"], "requiere": ["sin_resolucion_final"], "senales": ["archivo"],
     "plantilla": "generica"},
    {"id": "pago", "patron": r"solucion o pago|extincion de la obligacion", "nombre": "Pago o extinción de la obligación",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": [], "requiere": ["titulo_ejecucion"],
     "senales": ["archivo"], "plantilla": "generica"},
    {"id": "mediacion", "patron": r"acuerdo de mediacion", "nombre": "Acuerdo de mediación", "tipo": "AUTO INTERLOCUTORIO",
     "emisor": "juez", "decisiva": True, "articulos": [], "requiere": ["sin_resolucion_final"], "senales": ["archivo"],
     "plantilla": "generica"},
    {"id": "desistimiento", "patron": r"desistimiento", "nombre": "Desistimiento", "tipo": "AUTO INTERLOCUTORIO",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 237", "Art. 238", "Art. 239"],
     "requiere": ["sin_resolucion_final"], "senales": ["archivo"], "plantilla": "generica"},
    {"id": "apelacion", "patron": r"recurso de apelacion|apelacion", "nombre": "Recurso de apelación",
     "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": True, "articulos": ["Art. 256", "Art. 257"],
     "requiere": ["resolucion_final", "plazo_apelacion_vigente"], "senales": ["apelacion"], "plantilla": "generica"},
    {"id": "excepcion", "patron": r"excepcion", "nombre": "Excepción previa", "tipo": "AUTO INTERLOCUTORIO",
     "emisor": "juez", "decisiva": True, "articulos": ["Art. 153"], "requiere": ["citacion", "sin_resolucion_final"], "senales": [],
     "plantilla": "generica"},
    {"id": "allanamiento", "patron": r"allanamiento", "nombre": "Allanamiento", "tipo": "RESOLUCION", "emisor": "juez",
     "decisiva": True, "articulos": ["Art. 241", "Art. 244"], "requiere": ["sin_resolucion_final"], "senales": [],
     "plantilla": "generica"},
    {"id": "transaccion", "patron": r"transaccion", "nombre": "Transacción", "tipo": "RESOLUCION", "emisor": "juez",
     "decisiva": True, "articulos": ["Art. 235"], "requiere": ["sin_resolucion_final"], "senales": ["archivo"], "plantilla": "generica"},
    # Trámites: no hacen avanzar la causa por sí solos (la decisión validada es la siguiente decisiva).
    {"id": "notificacion", "patron": r"^notificacion$|^notificacion ", "nombre": "Notificación", "tipo": "AUTO DE SUSTANCIACION",
     "emisor": "juez", "decisiva": False, "articulos": ["Art. 65"], "requiere": [], "senales": ["notificacion"],
     "plantilla": "tramite"},
    {"id": "tramite", "patron": r"^(?:razon|sentar razon|oficio|copias certificadas|acta general|atender peticion|razon para audiencia|"
                                 r"desglose|cambio de defensor|recepcion del proceso$|recepcion de copias|avoca conocimiento|"
                                 r"reconocimiento de firma|senalamiento de dia y hora|suspension y nuevo senalamiento|"
                                 r"nueva convocatoria|convocatoria audiencia de conciliacion|acta de audiencia de conciliacion|"
                                 r"acta resumen|caucion|multas|prueba nueva|solicitud de dialogo|envio de citacion|"
                                 r"juramento de desconocimiento|derivacion a mediacion|excusa|admitir excusa|inadmitir excusa)",
     "nombre": "Trámite", "tipo": "AUTO DE SUSTANCIACION", "emisor": "juez", "decisiva": False, "articulos": [],
     "requiere": [], "senales": [], "plantilla": "tramite"},
]
DEFAULT_FAMILY = {"id": "actuacion", "patron": "", "nombre": "Actuación", "tipo": "AUTO DE SUSTANCIACION",
                  "emisor": "juez", "decisiva": True, "articulos": [], "requiere": [], "senales": [], "plantilla": "generica"}

# Precondiciones: descripción y norma que las exige.
CHECKS = {
    "resolucion_final": ("Existe una resolución que pone fin a la instancia (sentencia, conciliación, abandono…)", "Art. 99"),
    "sin_resolucion_final": ("Aún no se ha dictado resolución que ponga fin a la instancia", "Art. 100"),
    "sin_apelacion": ("No consta recurso de apelación pendiente", "Art. 99 num. 3"),
    "plazo_apelacion_vencido": ("Venció el término de diez días para apelar desde la notificación", "Art. 257"),
    "plazo_apelacion_vigente": ("El término de diez días para apelar sigue corriendo", "Art. 257"),
    "apelacion": ("Consta un recurso de apelación concedido", "Art. 256"),
    "titulo_ejecucion": ("Existe título de ejecución: resolución ejecutoriada o conciliación aprobada", "Art. 363"),
    "no_ejecucion_iniciada": ("La ejecución aún no ha iniciado", "Art. 371"),
    "sin_ejecutoria": ("La resolución final aún no ha sido declarada ejecutoriada", "Art. 99"),
    "ejecucion_iniciada": ("La ejecución ya inició (inicio o liquidación pericial)", "Art. 372"),
    "obligacion_dineraria": ("La resolución impone una obligación de pago que requiere liquidación", "Art. 371"),
    "mandamiento": ("Consta mandamiento de ejecución", "Art. 372"),
    "inactividad_seis_meses": ("Seis meses sin gestión útil de las partes desde la última providencia", "Art. 245"),
    "abandono_procedente": ("La causa no está en etapa de ejecución ni en otro caso de improcedencia", "Art. 247"),
    "convocatoria": ("Consta convocatoria a audiencia", "Art. 333"),
    "audiencia": ("Se realizó la audiencia (acta)", "Art. 93"),
    "sin_audiencia": ("La audiencia aún no se ha realizado", "Art. 333"),
    "acta_citacion_realizada": ("El citador registró la citación practicada", "Art. 53"),
    "acta_citacion_fallida": ("El citador registró que no pudo citar", "Art. 53"),
    "contestacion_presentada": ("La parte demandada contestó la demanda", "Art. 151"),
    "sin_contestacion": ("Venció el término para contestar sin contestación", "Art. 157"),
    "citacion": ("La parte demandada fue citada", "Art. 53"),
    "calificacion": ("La demanda fue calificada", "Art. 146"),
    "completar_ordenado": ("Se ordenó completar la demanda", "Art. 146"),
    "ejecutoriada": ("La resolución final está ejecutoriada", "Art. 99"),
}


@lru_cache(maxsize=8192)
def family_of(label: str) -> dict:
    """Familia procesal de una actividad por su nombre (sin tildes, minúsculas)."""
    text = re.sub(r"\s+", " ", fold(label or "")).strip()
    for fam in FAMILIES:
        if re.search(fam["patron"], text):
            return fam
    return DEFAULT_FAMILY


def family_by_id(fid: str) -> dict:
    return next((f for f in FAMILIES if f["id"] == fid), DEFAULT_FAMILY)


def catalog_hash() -> str:
    return hashlib.sha256(json.dumps({"f": FAMILIES, "c": CHECKS}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
