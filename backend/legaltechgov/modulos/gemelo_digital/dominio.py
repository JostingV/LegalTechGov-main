"""Modelo experto del dominio auditado (portal de la Función Judicial) y firmas tecnológicas."""

import re


def cj_model():
    """Modelo experto del SDT del CJ (componentes, capas y dimensiones de madurez)."""
    colorTypes = {"external":"#ff9a3c","modern":"#10e98c","legacy":"#ff4d6d","service":"#a855f7",
                  "data":"#00e5ff","semantic":"#b060ff","compliance":"#60a5fa","strategic":"#ffc947"}
    layers = [
        {"id":"l_ext","label":"CIUDADANIA / EXTERNAL","x":8,"y":8,"width":120,"height":690,"fill":"#0a1020"},
        {"id":"l_front","label":"PRESENTACION / FRONTEND","x":136,"y":8,"width":152,"height":690,"fill":"#0a1018"},
        {"id":"l_leg","label":"INTEGRACION LEGACY","x":296,"y":8,"width":152,"height":690,"fill":"#160a12"},
        {"id":"l_svc","label":"APLICACIONES / SERVICIOS","x":456,"y":8,"width":152,"height":690,"fill":"#100a1a"},
        {"id":"l_data","label":"DATOS & WEB SEMANTICA","x":616,"y":8,"width":164,"height":690,"fill":"#081820"},
        {"id":"l_gov","label":"GOBERNANZA & COMPLIANCE","x":788,"y":8,"width":172,"height":690,"fill":"#081020"},
        {"id":"l_str","label":"ESTRATEGIA / INNOVACION","x":968,"y":8,"width":160,"height":690,"fill":"#1a1608"},
    ]
    def s(i,l,sub,ct,x,y,st,m,d,ev="",dim=""):
        return {"id":i,"label":l,"subtitle":sub,"colorType":ct,"x":x,"y":y,"width":140,"height":46,
                "status":st,"maltg_ref":m,"description":d,"evidence":ev,"dimension":dim}
    services = [
        s("ciudadano","Ciudadano","Usuario final","external",16,150,"active",["LegalTech_Domain"],"Ciudadano que consulta causas y tramites via portal y SATJE."),
        s("abogado","Abogado","Firma electronica","external",16,260,"active",["Digital_Signature","eIDAS_Compliance"],"Profesional que opera e-SATJE con firma electronica."),
        s("interop_ent","Entidades","TCE / Fiscalia","external",16,370,"partial",["Court_System_Integration","Interoperability"],"Otras entidades de la Funcion Judicial; codigo fuente SATJE entregado al TCE (2024).","TCE recibe codigo SATJE (2024)","D2"),
        s("portal_wp","Portal CJ","WordPress+Elementor","legacy",144,70,"legacy",["Technology_Architecture"],"Portal publico sobre WordPress + Elementor (PHP/jQuery, CMS acoplado).","meta-generator Elementor","D2"),
        s("satje_spa","SATJE v4","SPA desacoplada","modern",144,160,"active",["APIs","Technology_Architecture"],"Consulta de Procesos SATJE v4.0.1: SPA moderna desacoplada.","SPA v4.0.1","D2"),
        s("esatje","e-SATJE OGJE","Gestion 24/7","modern",144,250,"active",["Case_Management","Workflows","Digital_Signature"],"Oficina de Gestion Judicial Electronica (e-SATJE 2020), 24/7.","e-SATJE 2020","D2"),
        s("supa","SUPA","Pensiones aliment.","service",144,340,"active",["Case_Management"],"Sistema Unico de Pensiones Alimenticias."),
        s("serv_linea","Servicios en Linea","Hub de servicios","service",144,430,"partial",["Service_Catalog"],"Hub que enlaza aplicaciones heredadas y modernas."),
        s("jsf_remates","Remates JSF","PrimeFaces/.jsf","legacy",304,80,"legacy",["Technology_Architecture"],"Remates Judiciales sobre JavaServer Faces (portal.jsf).","remates portal.jsf","D2"),
        s("jsf_dir","Directorio JSF",".jsf heredado","legacy",304,170,"legacy",["Technology_Architecture"],"Directorio telefonico sobre JSF (directorio.jsf).","directorio.jsf","D2"),
        s("php_siscadep","SISCADEP","Guia .php","legacy",304,260,"legacy",["Technology_Architecture"],"Guia de Servicios sobre PHP heredado (frmConsultaExterna.php).","siscadep .php","D2"),
        s("citaciones","Citaciones","Consulta","service",304,350,"active",["Notarization"],"Consulta de Citaciones Judiciales."),
        s("biometrico","Biometrico","Control interno","legacy",304,440,"legacy",["IAM","Access_Control"],"Sistema biometrico institucional."),
        s("gestion_doc","Gestion Documental","Interno","service",464,80,"partial",["Case_Management","Audit_Trail"],"Sistema de gestion documental institucional."),
        s("concursos","Concursos","Seleccion jueces","service",464,170,"active",["Workflows"],"Sistema de Concursos para meritocracia judicial."),
        s("mediacion","Mediacion","CNM","service",464,260,"active",["Smart_Legal_Contracts"],"Centro Nacional de Mediacion."),
        s("exp_disc","Expedientes Disc.","Disciplinario","compliance",464,350,"partial",["Compliance","Audit","Regulatory_Compliance_Engine"],"Expedientes/resoluciones disciplinarias (COFJ); automatizacion parcial.","Portal expedientes disc.","D4"),
        s("escuela","Escuela FJ","Formacion","service",464,440,"active",["Legal_Knowledge_Base"],"Escuela de la Funcion Judicial."),
        s("estadistica","Portal Estadistica","HTML estatico","data",624,70,"partial",["Data_Portal","Strategic_KPIs"],"Portal de Estadisticas Judiciales (HTML/descargas), no Linked Data.","portalestadistica.html","D1"),
        s("datos_abiertos","Datos Abiertos","CKAN nacional","data",624,160,"partial",["OpenData_Layer","DCAT_Catalog","Open_Standards"],"Participacion en datosabiertos.gob.ec (CKAN/DCAT), sin JSON-LD judicial propio.","datosabiertos.gob.ec/cj","D1"),
        s("justicia_abierta","Justicia Abierta","En construccion","data",624,250,"planned",["OpenData_Layer","Data_Portal"],"Portal unico de datos abiertos 'Justicia Abierta', en construccion.","Portal Justicia Abierta","D1"),
        s("bdd_jur","Repositorio Jurisd.","BDD operativa","data",624,340,"active",["Data_Lakes","Provenance"],"Repositorio que integra datos jurisdiccionales/operativos diarios.","","D1"),
        s("semantic_layer","Capa Semantica","Ontologias/JSON-LD","semantic",624,430,"absent",["JSON_LD","FAIR_Principles","Open_API_Spec","Interoperability"],"AUSENTE: sin ontologias/Linked Data/JSON-LD/FAIR judicial. Oportunidad MALTG.","Sin Web Semantica publica","D1"),
        s("dt_judicial","Gemelos Digitales","DT judicial","semantic",624,520,"absent",["Process_Mining","Predictive_Analytics","Symbolic_Reasoner"],"AUSENTE: sin facilidades para Gemelos Digitales Judiciales.","Sin Digital Twins","D1"),
        s("iso37001","ISO 37001 SGAS","Antisoborno","compliance",796,70,"active",["Compliance","MEA03_Compliance","Ethics","Risk_Assessment"],"Sistema de Gestion Antisoborno ISO 37001 (Resol. CJ-DG-2025-049).","CJ-DG-2025-049","D4"),
        s("compliance_jud","Compliance Judicial","Modelo gestion","compliance",796,160,"partial",["Regulatory_Compliance_Engine","Governance_Compliance_Layer"],"Modelo de Gestion para el Compliance Judicial (documento).","Modelo Compliance Judicial","D4"),
        s("sist_disc","Sistema Disciplinario","Modernizacion","compliance",796,250,"planned",["Audit_Trail","Continuous_Monitoring","DSS05_Security_Services"],"Modernizacion del sistema disciplinario con plataforma de ultima generacion.","Modernizacion disciplinario","D4"),
        s("denuncias","Denuncias Corrupcion","Canal digital","compliance",796,340,"active",["Detect_Function"],"Canales de Denuncias de Actos de Corrupcion.","","D4"),
        s("plan_integridad","Plan Integridad","2024-2028","compliance",796,430,"active",["Govern_Function","Regulation"],"Adhesion al Plan Nacional de Integridad Publica 2024-2028.","Plan Integridad 2024-2028","D4"),
        s("lotaip","LOTAIP","Transparencia","compliance",796,520,"active",["Audit","Regulation","Metrics"],"Portal de transparencia LOTAIP y rendicion de cuentas."),
        s("plan_estr","Plan Estrategico","2026-2031","strategic",976,120,"active",["Strategic_Layer","Strategic_KPIs","Planning"],"Plan Estrategico 2026-2031 aprobado por el Pleno.","Pleno aprueba PE 2026-2031","D3"),
        s("eje_digital","Eje Transf. Digital","Innovacion tecno.","strategic",976,230,"partial",["Architecture_Vision","Roadmap","Migration_Planning"],"Eje 'Transformacion digital e innovacion tecnologica' del PE.","Eje transf. digital","D3"),
        s("plan_inv","Plan Inversion","2026-2029","strategic",976,340,"active",["Investment_Governance","Value_Realization"],"Plan Anual y Plurianual de Inversion 2026-2029.","Plan Inversion 2026-2029","D3"),
        s("infra_obsoleta","Infra Obsoleta","Riesgo 90%","legacy",976,450,"legacy",["Technology_Architecture","APO12_Risk"],"Brecha critica: ~90% de la infraestructura tecnologica obsoleta.","90% infra obsoleta","D3"),
    ]
    connections = [
        ("ciudadano","portal_wp","solid"),("ciudadano","satje_spa","solid"),("abogado","satje_spa","solid"),
        ("abogado","esatje","solid"),("interop_ent","satje_spa","dashed"),("portal_wp","serv_linea","solid"),
        ("satje_spa","esatje","solid"),("satje_spa","bdd_jur","solid"),("esatje","gestion_doc","solid"),
        ("serv_linea","jsf_remates","solid"),("serv_linea","php_siscadep","solid"),("serv_linea","citaciones","solid"),
        ("serv_linea","jsf_dir","dashed"),("supa","bdd_jur","solid"),("concursos","bdd_jur","solid"),
        ("gestion_doc","bdd_jur","solid"),("exp_disc","sist_disc","solid"),("bdd_jur","estadistica","solid"),
        ("bdd_jur","datos_abiertos","solid"),("datos_abiertos","justicia_abierta","dashed"),
        ("bdd_jur","semantic_layer","dashed"),("semantic_layer","dt_judicial","dashed"),
        ("datos_abiertos","semantic_layer","dashed"),("sist_disc","iso37001","solid"),
        ("denuncias","iso37001","solid"),("iso37001","compliance_jud","solid"),
        ("plan_integridad","compliance_jud","solid"),("lotaip","compliance_jud","dashed"),
        ("plan_estr","eje_digital","solid"),("eje_digital","plan_inv","solid"),
        ("eje_digital","satje_spa","dashed"),("plan_inv","infra_obsoleta","solid"),
    ]
    connections = [{"from":a,"to":b,"style":c} for a,b,c in connections]
    scale = [
        {"level":1,"name":"Inicial","range":"0-20","desc":"Procesos manuales / ad-hoc, sin estructura digital."},
        {"level":2,"name":"En Transicion","range":"21-40","desc":"Islas digitales, datos en silos, sin interoperabilidad."},
        {"level":3,"name":"Definido","range":"41-60","desc":"Procesos definidos y portales modernos emergentes; brechas de ejecucion."},
        {"level":4,"name":"Gestionado","range":"61-80","desc":"Servicios medidos, APIs e integracion semantica parcial."},
        {"level":5,"name":"Optimizado / Semantico","range":"81-100","desc":"Datos enlazados, gemelos digitales, automatizacion gobernada."},
    ]
    dimensions = [
        {"id":"D1","key":"datos_interop_semantica","label":"Capa de Datos e Interoperabilidad Semantica",
         "maltg_layer":"Technology_Integration_Layer / OpenData_Layer",
         "maltg_refs":["JSON_LD","DCAT_Catalog","OpenData_Layer","FAIR_Principles","Open_Standards","Interoperability","Data_Portal"],
         "score":28,"weight":0.25,
         "findings":["Estadistica judicial via Portal de Estadisticas (HTML) y participacion en el CKAN nacional datosabiertos.gob.ec (DCAT).",
                     "Repositorio que integra datos jurisdiccionales/operativos diarios; portal 'Justicia Abierta' en construccion."],
         "gaps":["Sin evidencia de ontologias, Web Semantica, JSON-LD ni Linked Data judicial.",
                 "Sin facilidades para Gemelos Digitales Judiciales ni API abierta documentada.",
                 "Datos como descargas/HTML (silos), no recursos FAIR interoperables."]},
        {"id":"D2","key":"arquitectura_integracion","label":"Arquitectura de Integracion (APIs y Frontend)",
         "maltg_layer":"Technology_Integration_Layer / Foundation (TOGAF Tech)",
         "maltg_refs":["APIs","Open_API_Spec","Technology_Architecture","Orchestration","Service_Catalog"],
         "score":42,"weight":0.25,
         "findings":["SATJE 'Consulta de Procesos' migro a una SPA moderna y desacoplada (v4.0.1).",
                     "e-SATJE (OGJE) ofrece gestion judicial electronica 24/7."],
         "gaps":["El portal publico depende de WordPress + Elementor (PHP/jQuery, acoplado).",
                 "Persisten aplicaciones heredadas JSF/PrimeFaces (.jsf) y PHP (remates, directorio, SISCADEP).",
                 "Sin API REST publica documentada (OpenAPI) ni API gateway de integracion."]},
        {"id":"D3","key":"transformacion_innovacion","label":"Transformacion e Innovacion Declarada",
         "maltg_layer":"Strategic_Layer",
         "maltg_refs":["Strategic_Layer","Architecture_Vision","Roadmap","Strategic_KPIs","Investment_Governance","Migration_Planning"],
         "score":55,"weight":0.25,
         "findings":["Plan Estrategico 2026-2031 con eje explicito 'Transformacion digital e innovacion tecnologica'.",
                     "Plan de Inversion 2026-2029 prioriza la transformacion del sistema digital."],
         "gaps":["Brecha de ejecucion: el CJ reconoce ~90% de infraestructura tecnologica obsoleta.",
                 "Alta intencion declarada con baja materializacion real en la arquitectura desplegada."]},
        {"id":"D4","key":"compliance_automatizacion","label":"Cumplimiento Regulatorio y Automatizacion (Compliance)",
         "maltg_layer":"Governance_Compliance_Layer",
         "maltg_refs":["Compliance","MEA03_Compliance","Regulatory_Compliance_Engine","Audit_Trail","Ethics","Govern_Function","Risk_Assessment"],
         "score":58,"weight":0.25,
         "findings":["Sistema de Gestion Antisoborno ISO 37001 (Resol. CJ-DG-2025-049; Politica Antisoborno 2025).",
                     "Modelo de Compliance Judicial, canales de denuncia y Plan Nacional de Integridad 2024-2028.",
                     "Modernizacion del sistema disciplinario con plataforma de ultima generacion."],
         "gaps":["Compliance sustentado mayormente en politicas/PDF, no en motores regulatorios automatizados.",
                 "Automatizacion de procesos disciplinarios en transicion (anunciada, no consolidada)."]},
    ]
    # slug = referencia estable al snapshot /digitalShadow/scraping/<run>/<slug>.html (trazabilidad campo→fuente)
    sources = [
        {"slug":"portal_cj","label":"Portal CJ","url":"https://www.funcionjudicial.gob.ec/","dimensiones":["D2"]},
        {"slug":"satje_spa","label":"SATJE Consulta de Procesos (SPA v4.0.1)","url":"https://procesosjudiciales.funcionjudicial.gob.ec/busqueda","dimensiones":["D2"]},
        {"slug":"esatje_ogje","label":"e-SATJE 2020 (OGJE)","url":"https://www.funcionjudicial.gob.ec/satje/","dimensiones":["D2"]},
        {"slug":"plan_estrategico_2026_2031","label":"Plan Estrategico 2026-2031","url":"https://www.funcionjudicial.gob.ec/el-pleno-aprueba-el-plan-estrategico-2026-2031-para-transformar-la-funcion-judicial/","dimensiones":["D3"]},
        {"slug":"inversion_transf_digital","label":"Inversion en transformacion digital / infra obsoleta","url":"https://www.funcionjudicial.gob.ec/consejo-de-la-judicatura-prioriza-inversion-en-la-transformacion-digital-repotenciacion-de-la-infraestructura-y-combate-a-la-impunidad/","dimensiones":["D3"]},
        {"slug":"iso37001_sgas","label":"ISO 37001 Antisoborno (SGAS)","url":"https://www.funcionjudicial.gob.ec/sistema-de-gestion-antisoborno-de-acuerdo-a-la-norma-iso-37001/","dimensiones":["D4"]},
        {"slug":"modernizacion_disciplinario","label":"Modernizacion del sistema disciplinario","url":"https://www.funcionjudicial.gob.ec/consejo-de-la-judicatura-modernizara-su-sistema-disciplinario-con-plataforma-de-ultima-generacion-y-controles-de-seguridad/","dimensiones":["D4"]},
        {"slug":"plan_integridad_2024_2028","label":"Plan Nacional de Integridad Publica 2024-2028","url":"https://www.funcionjudicial.gob.ec/consejo-de-la-judicatura-se-adhiere-al-plan-nacional-de-integridad-publica-y-lucha-contra-la-corrupcion-2024-2028/","dimensiones":["D4"]},
        {"slug":"justicia_abierta","label":"Justicia Abierta — datos abiertos judiciales","url":"https://www.funcionjudicial.gob.ec/consejo-de-la-judicatura-trabaja-en-el-portal-unico-de-datos-abiertos-y-estadistica-judicial-justicia-abierta-transparentando-la-informacion-para-combatir-la-corrupcion/","dimensiones":["D1"]},
        {"slug":"ckan_datosabiertos_cj","label":"Datos Abiertos Ecuador (CKAN) — organizacion CJ","url":"https://datosabiertos.gob.ec/dataset/?organization=cj","dimensiones":["D1"]},
        {"slug":"portal_estadisticas","label":"Portal de Estadisticas Judiciales","url":"https://fsweb.funcionjudicial.gob.ec/estadisticas/datoscj/portalestadistica.html","dimensiones":["D1"]},
    ]
    return colorTypes, layers, services, connections, scale, dimensions, sources


def level_for(score, scale):
    for it in scale:
        lo, hi = [int(x) for x in it["range"].split("-")]
        if lo <= score <= hi:
            return f'Nivel {it["level"]} · {it["name"]}'
    return "n/d"


# Firmas de plataforma: (etiqueta, subtítulo, regex, capa destino)
TECH_SIGNATURES = [
    ("WordPress",   "CMS acoplado",     r"wp-content|wp-includes",      "l_front"),
    ("Elementor",   "Page builder",     r"elementor",                   "l_front"),
    ("jQuery",      "JS heredado",      r"jquery[.\-/]",                "l_front"),
    ("Bootstrap",   "Framework CSS",    r"bootstrap(\.min)?\.(css|js)", "l_front"),
    ("Font Awesome","Iconografia",      r"font-?awesome",               "l_front"),
    ("Google TM",   "Analitica 3os",    r"googletagmanager|gtag\(",     "l_front"),
    ("reCAPTCHA",   "Anti-bot 3os",     r"recaptcha",                   "l_front"),
    ("JSF",         "JavaServer Faces", r"\.jsf\b",                     "l_leg"),
    ("PHP",         "Script heredado",  r"\.php\b",                     "l_leg"),
    ("ASP.NET",     "Script heredado",  r"\.aspx\b",                    "l_leg"),
]


# Subdominios cuyo nombre sugiere integración/infraestructura, no cara al público
SUBDOM_INTEGRACION = ("intranet", "ms", "api", "ws", "fsweb", "sso", "ldap")


def dominio_registrable(host: str) -> str:
    """funcionjudicial.gob.ec a partir de www.funcionjudicial.gob.ec (ccTLD de 2 niveles)."""
    partes = (host or "").lower().split(".")
    return ".".join(partes[-3:]) if len(partes) >= 3 else ".".join(partes)


def ya_modelado(token: str, services) -> bool:
    """¿El modelo experto ya cubre este token? Compara con límite de palabra
    contra id, etiqueta, subtítulo, descripción y evidencia de cada componente."""
    if not token:
        return True
    rx = re.compile(r"\b" + re.escape(token.lower()) + r"\b")
    for s in services:
        blob = " ".join(str(s.get(k, "")) for k in
                        ("id", "label", "subtitle", "description", "evidence")).lower()
        if rx.search(blob):
            return True
    return False


def base_por_capa(layers, services):
    """Para cada capa: (x de su columna, primer y libre bajo lo ya colocado)."""
    PASO, ALTO = 90, 46
    base = {}
    for lay in layers:
        x0, x1 = lay["x"], lay["x"] + lay["width"]
        propios = [s for s in services if x0 <= s.get("x", -1) < x1]
        col_x = (propios[0]["x"] if propios else x0 + 8)
        tope = max((s["y"] + s.get("height", ALTO) for s in propios), default=lay["y"] + 54)
        base[lay["id"]] = (col_x, tope + (PASO - ALTO))
    return base
