"""Cliente HTTP del scraper: descarga las páginas públicas del dominio auditado."""

import os
import re
import ssl
import time
import urllib.request

from legaltechgov.compartido.datos import utcnow_iso


# ═══════════════════════════════════════════════════════════════════
#  SDT_CJ — Modelo Digital Estructural (SDT) del Consejo de la Judicatura (CJ)
#  Web scraping del portal funcionjudicial.gob.ec + análisis de madurez
#  LegalTech contra MALTG_ontology.owl → /data/SDT_CJ.json (JSON-LD)
# ═══════════════════════════════════════════════════════════════════
CJ_TARGETS = {
    "portal":      "https://www.funcionjudicial.gob.ec/",
    "satje_spa":   "https://procesosjudiciales.funcionjudicial.gob.ec/busqueda",
    "esatje":      "https://www.funcionjudicial.gob.ec/satje/",
    "estadistica": "https://fsweb.funcionjudicial.gob.ec/estadisticas/datoscj/portalestadistica.html",
    "iso37001":    "https://www.funcionjudicial.gob.ec/sistema-de-gestion-antisoborno-de-acuerdo-a-la-norma-iso-37001/",
}


# Protocolo reproducible (ver /digitalShadow/PROTOCOLO.md)
SCRAPER_UA = "MALTG-SDT-Auditor/1.0 (+legaltech-governance-scraper; protocolo v1)"


def http_get(url, timeout=8):
    """GET con stdlib (sin dependencias). Devuelve (status, html, headers)."""
    ctx = ssl.create_default_context()
    # Verificación TLS activada por defecto. Solo para portales con certificados
    # inválidos se puede desactivar de forma explícita (SCRAPER_INSECURE_TLS=1).
    if os.getenv("SCRAPER_INSECURE_TLS", "0") == "1":
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": SCRAPER_UA,
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read(400_000)
        enc = r.headers.get_content_charset() or "utf-8"
        return r.status, raw.decode(enc, "replace"), dict(r.headers)


def scrape_cj():
    """Scraping en vivo del ecosistema CJ → fingerprints tecnológicos y evidencias."""
    rep = {"scanned_at": utcnow_iso(),
           "targets": {}, "signals": {}, "online": False, "errors": []}
    portal_html = ""
    for key, url in CJ_TARGETS.items():
        t0 = time.time()
        try:
            status, html, headers = http_get(url)
            if key == "portal":
                portal_html = html
            rep["targets"][key] = {
                "url": url, "status": status, "ok": 200 <= status < 400,
                "bytes": len(html), "ms": int((time.time() - t0) * 1000),
                "generator": headers.get("X-Generator") or headers.get("generator") or "",
            }
            rep["online"] = True
        except Exception as e:
            rep["targets"][key] = {"url": url, "ok": False, "error": str(e)[:160]}
            rep["errors"].append(f"{key}: {e}")
    pl = portal_html.lower()
    sig = rep["signals"]
    sig["wordpress_elementor"] = ("elementor" in pl) or ("wp-content" in pl)
    sig["jsf_legacy_links"]    = len(re.findall(r'\.jsf', portal_html, re.I))
    sig["php_legacy_links"]    = len(re.findall(r'\.php', portal_html, re.I))
    sig["satje_spa_modern"]    = "procesosjudiciales" in pl
    sig["open_data_ref"]       = ("datosabiertos" in pl) or ("justicia-abierta" in pl) or ("estadistica" in pl)
    sig["iso37001_ref"]        = ("37001" in pl) or ("antisoborno" in pl)
    sig["disciplinary_ref"]    = "disciplinari" in pl
    sig["json_ld_semantic"]    = ('application/ld+json' in pl) or ('"@context"' in portal_html)
    sig["public_api_spec"]     = bool(re.search(r'swagger|openapi|/api/v\d', portal_html, re.I))
    return rep
