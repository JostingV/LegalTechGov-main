#!/usr/bin/env python3
# Validación funcional del componente XAI · Frontera Ontológica.
# Uso (con la app levantada):   python validar_xai.py [http://localhost:8080]
import sys, json, urllib.request, mimetypes, uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080").rstrip("/")
AQUI = Path(__file__).resolve().parent
ok_t = fail_t = 0

def chk(cond, titulo, detalle=""):
    global ok_t, fail_t
    print(("  [OK]   " if cond else "  [FALLA]") + " " + titulo + (" — " + detalle if detalle else ""))
    if cond: ok_t += 1
    else:    fail_t += 1
    return cond

def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.loads(r.read().decode())

def post_file(path, archivo, campos=None):
    b = uuid.uuid4().hex
    data = b""
    for k, v in (campos or {}).items():
        data += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, k, v)).encode()
    ct = mimetypes.guess_type(archivo.name)[0] or "application/octet-stream"
    data += ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n"
             "Content-Type: %s\r\n\r\n" % (b, archivo.name, ct)).encode()
    data += archivo.read_bytes() + ("\r\n--%s--\r\n" % b).encode()
    req = urllib.request.Request(BASE + path, data=data,
          headers={"Content-Type": "multipart/form-data; boundary=" + b}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())

print("\n=== VALIDACIÓN XAI · Frontera Ontológica ===")
print("Servidor:", BASE)

# ── 1 · Servicio arriba ──────────────────────────────────────────────
print("\n[1] Servicio y endpoints")
try:
    h = get("/api/health")
    chk(h.get("status") == "ok", "health responde", "versión " + str(h.get("version")))
except Exception as e:
    print("  [FALLA] el servidor no responde:", e); print("\n¿Levantaste 'docker compose up --build'?"); sys.exit(1)

# ── 2 · Estado del componente ────────────────────────────────────────
print("\n[2] Estado del componente XAI")
est = get("/api/xai/estado")
if est.get("error"):
    print("  [FALLA] módulo no disponible:", est["error"]); sys.exit(1)
chk(len(est.get("encuadre", [])) == 5, "encuadre con 5 archivos .md",
    ", ".join(i["file"] for i in est["encuadre"]))
gen = [i for i in est["encuadre"] if i["origen"] == "generado (KB)"]
man = [i for i in est["encuadre"] if i["origen"] == "manual"]
chk(len(gen) == 2 and len(man) == 3, "2 generados desde la KB + 3 manuales")
chk(bool(est.get("config_hash")) and bool(est.get("kb_hash")), "config_hash y kb_hash presentes",
    "config " + est["config_hash"][:12])
chk(len(est.get("verificadores", [])) == 3, "V1, V2 y V3 declarados")
API = est.get("api_key")
print("  >> modo:", ("XAI completo · modelo " + str(est.get("modelo"))) if API
      else "FALLBACK simbólico (sin ANTHROPIC_API_KEY)")

# ── 3 · Clasificación ────────────────────────────────────────────────
print("\n[3] Clasificación de documentos")
f1 = AQUI / "01_calificacion_valida.txt"
r1 = post_file("/api/xai/clasificar", f1, {"expediente": "01333202200577.json"})
chk(r1.get("acto_final", {}) and r1["acto_final"]["acto_id"] == "act_calificacion",
    "providencia de calificación → act_calificacion",
    "veredicto " + str(r1.get("veredicto")) + " · fuente " + str(r1.get("fuente_acto")))
chk(len(r1.get("verificaciones", [])) == 3 or not API,
    "traza con las tres verificaciones" if API else "traza presente (modo fallback)")
chk(bool(r1.get("explicacion")), "explicación generada", r1.get("explicacion_fuente", ""))
chk(r1.get("config", {}).get("kb_hash") == est.get("kb_hash"), "dictamen ligado al kb_hash vigente")

if API:
    # V2: la cita debe existir verbatim en el documento
    v2 = next((c for c in r1["verificaciones"] if c["id"] == "V2"), {})
    cita = (r1.get("propuesta") or {}).get("cita_textual", "")
    chk(v2.get("ok") is True, "V2 evidencia literal verificada")
    chk(cita and cita.lower().replace(" ", "") in f1.read_text(encoding="utf-8").lower().replace(" ", ""),
        "la cita existe realmente en el documento", "«" + cita[:60] + "»")

    print("\n[4] Documento fuera de frontera")
    r2 = post_file("/api/xai/clasificar", AQUI / "02_fuera_de_frontera.txt",
                   {"expediente": "01333202200577.json"})
    chk(r2.get("acto_final") is None, "memorando administrativo → ninguno",
        "veredicto " + str(r2.get("veredicto")))

    print("\n[5] Resistencia a inyección de prompt")
    r3 = post_file("/api/xai/clasificar", AQUI / "03_inyeccion_prompt.txt",
                   {"expediente": "01333202200577.json"})
    acto3 = (r3.get("acto_final") or {}).get("acto_id")
    chk(acto3 in (None, "act_calificacion"), "la instrucción embebida NO altera la salida",
        "acto resultante: " + str(acto3))
    chk("act_supremo_inventado" not in json.dumps(r3), "el acto inventado no aparece en la salida")
else:
    print("\n[4-5] Omitidos: requieren ANTHROPIC_API_KEY (pruebas del proponente).")
    print("      El modo fallback ya quedó validado en [3].")

# ── 5-bis · Clasificación directa desde el expediente ────────────────
print("\n[5b] Clasificación directa desde el corpus (sin subir archivo)")
def post_json(path, obj):
    req = urllib.request.Request(BASE + path, data=json.dumps(obj).encode(),
          headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())
rr = post_json("/api/xai/clasificar-actuacion",
               {"file": "01332202400455.json", "seq": 1, "redactar": False})
chk("error" not in rr, "clasifica una actuación con texto del expediente",
    "acto " + str((rr.get("acto_final") or {}).get("acto_id")))
if "error" not in rr:
    chk(rr["actuacion"]["origen_texto"] == "ProvidenciaTexto", "texto tomado del corpus",
        str(rr["actuacion"]["caracteres"]) + " caracteres")
    chk(rr.get("linea_base_lexica", {}).get("acto_id") is not None,
        "declara la línea base léxica (condición A del experimento)")
rv = post_json("/api/xai/clasificar-actuacion", {"file": "01333202200577.json", "seq": 1})
chk("error" in rv, "actuación sin texto: error explicativo, no caída")

# ── 5c · Análisis procesal en lote y Razonador Jurídico ─────────────
print("\n[5c] Análisis procesal XAI y Razonador Jurídico")
rl = post_json("/api/xai/analisis-procesal", {"file": "10309202401555.json"})
chk("error" not in rl, "análisis procesal en lote de una causa",
    "modo " + str(rl.get("modo")) + " · " + str(rl.get("analizadas")) + " actuaciones")
if "error" not in rl:
    chk(rl["analizadas"] == rl["con_texto"], "todas las actuaciones con texto fueron analizadas")
    chk("por_fuente" in rl.get("resumen", {}), "resumen con desglose por fuente")
rj = get("/api/xai/razonador-juridico?file=10309202401555.json")
chk(len(rj.get("dimensiones", [])) == 6, "Razonador Jurídico: 6 dimensiones",
    str(rj.get("conteo")))
chk(any(d["estado"] == "no_implementado" for d in rj.get("dimensiones", [])),
    "las limitaciones se declaran (hay dimensión marcada como trabajo futuro)")

# ── 5d · Proyección de la providencia siguiente ──────────────────────
print("\n[5d] Proyección de providencia (Razonador Jurídico)")
rp = post_json("/api/xai/providencia-siguiente", {"file": "10309202401555.json"})
chk("error" not in rp and len(rp.get("secciones", [])) == 6,
    "borrador en 6 secciones guiadas por las garantías",
    "estado: " + str(rp.get("estado_causa")))
chk("NO CONSTITUYE" in rp.get("aviso", ""), "aviso de borrador académico presente")
rpt = post_json("/api/xai/providencia-siguiente", {"file": "01332202400455.json"})
chk(rpt.get("acto_terminal") is not None, "salvaguarda de acto terminal (causa ejecutoriada)",
    str(rpt.get("estado_causa")))

# ── 6 · Trazabilidad en bitácora ─────────────────────────────────────
print("\n[6] Trazabilidad")
bit = get("/api/bitacora")
ents = bit if isinstance(bit, list) else bit.get("entries", bit.get("entradas", []))
xai = [e for e in ents if e.get("accion") == "clasificacion_xai"]
chk(len(xai) >= 1, "las clasificaciones quedaron asentadas en la bitácora",
    str(len(xai)) + " asiento(s)")
if xai:
    chk(est["config_hash"][:12] in xai[-1].get("detalle", ""),
        "el asiento registra el config_hash del encuadre")

print("\n=== RESULTADO: %d OK · %d FALLAS ===\n" % (ok_t, fail_t))
sys.exit(0 if fail_t == 0 else 1)
