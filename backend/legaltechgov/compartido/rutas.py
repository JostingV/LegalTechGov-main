"""Dónde vive cada dato: los volúmenes que docker-compose monta en el contenedor.

    /data          conocimiento COGEP, causas (LegalCase/, no versionadas), evaluaciones y ley
    /workflow      flujos BPMN de los procedimientos COGEP (solo lectura)
    /digitalShadow gemelos digitales y capturas del scraper (módulos 04 y 05)
    /frontend      portal estático (solo lectura)
"""

from pathlib import Path


DATA_DIR   = Path("/data")


SDT_DIR    = DATA_DIR / "sdt"                         # gemelos digitales estructurales (.json) — selector del tab Validación


OWL_PATH   = DATA_DIR / "MALTG_ontology.owl"


ONTO_JSON  = DATA_DIR / "MALTG_ontology.json"       # estructura (estrella) del grafo de ontología (tab 03)


ONTO_INFO  = DATA_DIR / "MALTG_ontologyInfo.json"   # detalles informativos por nodo (descripción, norma…)


EXP_DIR    = DATA_DIR / "LegalCase"        # decided cases (causas/juicios) JSON files


MALTG_PATH = DATA_DIR / "MALTG_architecture.json"  # JSON-LD multidimensional architecture


FRONT_DIR  = Path("/frontend")


# ── Digital Shadow (módulos "04 Get Digital Shadow" / "05 Digital Shadow
#    Maturity") — resultados de scraping fuera de /data, en su propio volumen
#    montado (ver docker-compose.yml → ./storage/digitalShadow:/digitalShadow).
DS_DIR         = Path("/digitalShadow")


DS_SCRAPING_DIR = DS_DIR / "scraping"              # snapshots + manifest + semillas del protocolo de scraping


SDT_CJ_PATH    = DS_DIR / "SDT_CJ.json"            # Modelo Digital Estructural (SDT) del dominio auditado (JSON-LD) — regenerado en cada scraping


DT_PATH        = DS_DIR / "DS_Synthetic.json"      # gemelo sintético — el que se carga por defecto en "05 Digital Shadow Maturity"


# Flujos BPMN de procedimientos COGEP: volumen propio, fuera de /data
# (ver docker-compose.yml -> ./storage/workflow:/workflow).
WF_DIR         = Path("/workflow")                 # JSON BPMN de procedimientos COGEP


# ─── Hierarchical Coverage Ψ ──────────────────────────────────────────────────
PESOS_AHP_PATH = DATA_DIR / "pesos_ahp.json"


KB_PATH = DATA_DIR / "cogep_kb.json"


# ── Feriados judiciales configurables (Art. 77 COGEP) — editable desde la UI ──
FERIADOS_PATH = DATA_DIR / "feriados_judiciales.json"


# ═══════════════════════════════════════════════════════════════════
#  EVIDENCIA REPRODUCIBLE & BITÁCORA — Protocolo de recolección (Fallo 2)
#  Snapshots con SHA-256 en /digitalShadow/scraping/<run>/ + manifest.json
#  (usado tanto por "04 Get Digital Shadow" como por el tab Bitácora · Evidencia)
#  Bitácora append-only encadenada por hash en /data/bitacora.json
# ═══════════════════════════════════════════════════════════════════
EV_DIR        = DS_SCRAPING_DIR


SEED_PATH     = EV_DIR / "sources_semilla.json"


PROTOCOL_PATH = DS_DIR / "PROTOCOLO.md"   # vive en la raíz de /digitalShadow (no es propio de una sola corrida)


BITACORA_PATH = DATA_DIR / "bitacora.json"


# ═══════════════════════════════════════════════════════════════════
#  CAPA ADAPTATIVA (MAPE-K) — Monitor→Analyze→Plan→Execute sobre las
#  ontologías (Knowledge). Ver PLAN_ADAPTATIVIDAD.md.
#  M1 Variabilidad fáctica (IVF) · M2 Process Drift (IDP) ·
#  M5 Trazabilidad (contexto_adaptacion + bitácora) · M6 Alertas.
# ═══════════════════════════════════════════════════════════════════
ADAPT_CFG_PATH = DATA_DIR / "adaptativo_config.json"


SALUD_CACHE    = DATA_DIR / "salud_global_cache.json"


# ═══════════════════════════════════════════════════════════════════
#  VALIDACIÓN ADAPTATIVA (PLAN_VALIDACION_ADAPTATIVA.md)
#  A1 gold standard + eval del razonador · A2 cambio normativo ·
#  A3 rúbrica + AHP + sensibilidad · A4 OWL + CQs · A5 muestra ·
#  Panel de supuestos del experto con límites min-max.
# ═══════════════════════════════════════════════════════════════════
GOLD_DIR       = DATA_DIR / "gold"


GOLD_PATH      = GOLD_DIR / "gold_standard.json"


EVAL_REPORT    = GOLD_DIR / "eval_report.json"


RUBRICA_PATH   = DATA_DIR / "rubrica_dimensiones.json"


EVID_DIM_PATH  = DATA_DIR / "evidencia_dimensiones.json"


KB_CHANGELOG   = DATA_DIR / "kb_changelog.json"


CQ_PATH        = DATA_DIR / "competency_questions.json"


COGEP_OWL_PATH = DATA_DIR / "COGEP_ontology.owl"


# ── Verificación externa (HermiT/Pellet/OOPS!) registrada por el experto ─
VERIF_EXT_PATH = DATA_DIR / "verificacion_externa.json"


# ── Doble evaluación de dimensiones con rúbrica + concordancia ───────
RUBRICA_EVAL_PATH = DATA_DIR / "eval_dimensiones.json"


COGEP_PDF = next(iter(sorted((DATA_DIR / "law").glob("*COGEP*.pdf"))), None) if (DATA_DIR / "law").exists() else None
