"""Planificador de rutas hasta el evento FIN (skill «ruta óptima» del Harness XAI).

Responde «¿cuál es el camino más óptimo para llegar al FIN?» con un cálculo reproducible:

Grafo: un nodo por familia procesal decisiva (sentencia, ejecutoria, inicio de ejecución…) y el
nodo «fin». Los arcos salen de dos fuentes verificables:

* BPMN: el diagrama une una actividad de la familia A con otra de la familia B (atravesando los
  trámites no decisivos) o con un evento FIN.
* Corpus: otras causas del mismo procedimiento pasaron de A a B. La causa evaluada se excluye
  (dejar-uno-fuera), igual que en el resto del harness.

Por arco:

* probabilidad P(B|A) = (causas A→B + α·[arco BPMN]) / Σ (causas A→X + α·[arco BPMN A→X]), α = 0,5:
  lo observado en causas reales, con un mínimo para lo que el diagrama permite y nadie recorrió.
* duración: mediana de días calendario entre ambas actuaciones en esas causas. Sin datos se usa el
  supuesto declarado del harness: 15 días hábiles (≈ 21 días calendario).

Validación legal paso a paso: la búsqueda no recorre el grafo a ciegas. En cada estado le pide al
Harness las opciones tras especular la ruta hasta ahí (las mismas precondiciones, plazos y
redacción del modo continuación) y solo avanza por las que proceden. Probabilidad de un paso:
P = λ·P(grafo) + (1−λ)·P(Harness), λ = 0,5, ambas normalizadas sobre las opciones válidas.
La familia genérica «actuacion» (actos sin tipificar) no forma parte del grafo.

Criterios (búsqueda de costo uniforme, sin pesos ocultos):

* recomendada — sigue en cada paso la opción mejor sustentada por el Harness y solo se aparta de ella
  cuando hace falta para llegar al FIN: costo de un paso = −ln(puntaje / mejor puntaje) + 0,01.
  (Maximizar el producto de probabilidades premiaría siempre la ruta más corta, y el puntaje del
  Harness no es una probabilidad calibrada.)
* rapida      — la más breve en tiempo estimado.
* corta       — la de menos actuaciones.
En «rapida» y «corta» los empates se resuelven por la ruta más probable. La probabilidad que se
informa (producto de P) es el respaldo combinado de la ruta, no una predicción del caso. Con presupuesto agotado,
el tramo final se completa con el grafo y se marca como no validado.
"""

from __future__ import annotations

import heapq
import itertools
import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from legaltechgov.modulos.harness.dominio.catalogo import DEFAULT_FAMILY, family_by_id, family_of
from legaltechgov.modulos.harness.dominio.flujo import ProcessModel
from legaltechgov.modulos.harness.dominio.ranking import Corpus, _cid, _lcs_f1


ALPHA = 0.5
LAMBDA = 0.5               # peso del grafo empírico frente al sustento del Harness en cada paso
MAX_EXPANSIONES = 30       # estados que el Harness evalúa por criterio (cada uno: especular y reordenar)
MAX_PASOS = 10
SUPUESTO_DIAS = 21          # 15 días hábiles sin impugnación (HYP_GAP_DAYS) ≈ 21 días calendario
FIN = "fin"
GENERICA = DEFAULT_FAMILY["id"]
CRITERIOS = {
    "recomendada": "la más respaldada por el sustento del Harness, el flujo BPMN y lo que hicieron otras causas",
    "rapida": "la más breve en tiempo estimado",
    "corta": "la de menos actuaciones",
}
EPS = 1e-3                  # desempate: entre rutas iguales en el criterio, la más probable
PASO = 0.01                 # costo mínimo de una actuación en «recomendada» (entre rutas sin desvíos, la más corta)
# Actuaciones que el juez solo dicta si las partes actúan antes (pagan, desisten, transigen, acuerdan…).
DE_LAS_PARTES = {"pago", "desistimiento", "retiro", "transaccion", "mediacion", "conciliacion", "allanamiento"}


@dataclass
class Arco:
    origen: str
    destino: str
    causas: int = 0                       # causas reales que pasaron de origen a destino
    bpmn: bool = False                    # el diagrama permite el paso
    dias: list[int] = field(default_factory=list)
    prob: float = 0.0
    sustento: float | None = None         # primer paso: puntaje del Harness (0–1)
    actividad: str | None = None          # primer paso: actividad BPMN concreta
    node_id: str | None = None
    validado: bool = False                # el Harness comprobó sus precondiciones legales en ese estado
    relativo: float = 1.0                 # puntaje / mejor puntaje entre las opciones válidas de ese estado

    @property
    def duracion(self) -> tuple[int, bool]:
        """(días estimados, ¿es un supuesto?). El FIN coincide con la última actuación decisiva."""
        if self.destino == FIN:
            return 0, False
        return (int(statistics.median(self.dias)), False) if self.dias else (SUPUESTO_DIAS, True)

    def costo(self, criterio: str) -> float:
        nlp = -math.log(max(self.prob, 1e-6))
        if criterio == "recomendada":
            return -math.log(max(self.relativo, 1e-6)) + PASO + EPS * nlp
        if criterio == "rapida":
            return self.duracion[0] + EPS * nlp
        return 1 + EPS * nlp


def _dias(a: str, b: str) -> int | None:
    try:
        d = (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except (TypeError, ValueError):
        return None
    return d if d >= 0 else None


def _decisive_successors(model: ProcessModel, node_id: str, origin: str, depth: int = 6) -> set[str]:
    """Familias decisivas alcanzables desde el nodo atravesando solo trámites no decisivos."""
    out, seen, frontier = set(), {node_id}, [node_id]
    for _ in range(depth):
        nxt = []
        for nid in frontier:
            for t in model.successors(nid):
                if t in seen:
                    continue
                seen.add(t)
                fam = family_of(model.nodes[t]["label"])
                if fam.get("decisiva") and fam["id"] != GENERICA:
                    if fam["id"] != origin:
                        out.add(fam["id"])
                else:
                    nxt.append(t)
        frontier = nxt
    return out


def _families(timeline) -> list[tuple[str, str]]:
    """Secuencia de familias identificadas (sin repeticiones consecutivas ni actos genéricos)."""
    seq: list[tuple[str, str]] = []
    for fam, fecha, _ in timeline:
        if fam != GENERICA and (not seq or seq[-1][0] != fam):
            seq.append((fam, fecha))
    return seq


def build_graph(model: ProcessModel, corpus: Corpus, exclude: str) -> dict[str, dict[str, Arco]]:
    arcos: dict[str, dict[str, Arco]] = defaultdict(dict)

    def arco(a: str, b: str) -> Arco:
        return arcos[a].setdefault(b, Arco(a, b))

    for name, timeline, done in corpus.timelines:
        if _cid(name) == _cid(exclude):
            continue
        seq = _families(timeline)
        pares = list(zip(seq, seq[1:])) + ([(seq[-1], (FIN, None))] if done and seq else [])
        vistos = set()
        for (a, da), (b, db) in pares:
            if (a, b) in vistos:                   # cada causa cuenta una vez por transición
                continue
            vistos.add((a, b))
            e = arco(a, b)
            e.causas += 1
            d = _dias(da, db) if db else None
            if d is not None:
                e.dias.append(d)
    for nid, node in model.nodes.items():
        fam = family_of(node["label"])
        if not fam.get("decisiva") or fam["id"] == GENERICA:
            continue
        for b in _decisive_successors(model, nid, fam["id"]):
            arco(fam["id"], b).bpmn = True
        if model.ends_from(nid):
            arco(fam["id"], FIN).bpmn = True
    for a, outs in arcos.items():
        den = sum(e.causas + ALPHA * e.bpmn for e in outs.values())
        for e in outs.values():
            e.prob = (e.causas + ALPHA * e.bpmn) / den if den else 0.0
    return dict(arcos)


def _dijkstra(arcos: dict[str, dict[str, Arco]], inicio: str, criterio: str, evitar: str) -> tuple[float, list[Arco]] | None:
    dist, prev = {inicio: 0.0}, {}
    heap = [(0.0, inicio)]
    while heap:
        d, n = heapq.heappop(heap)
        if n == FIN:
            ruta = []
            while n != inicio:
                e = prev[n]
                ruta.append(e)
                n = e.origen
            return d, list(reversed(ruta))
        if d > dist.get(n, math.inf):
            continue
        for e in arcos.get(n, {}).values():
            if e.destino == evitar:               # no volver a la familia de partida
                continue
            nd = d + e.costo(criterio)
            if nd < dist.get(e.destino, math.inf):
                dist[e.destino], prev[e.destino] = nd, e
                heapq.heappush(heap, (nd, e.destino))
    return None


def candidates(arcos: dict[str, dict[str, Arco]], actual: str, opciones: list[dict]) -> list[Arco]:
    """Pasos posibles desde un estado: solo opciones que el Harness declara procedentes.

    P = λ·P(grafo) + (1−λ)·P(Harness), ambas normalizadas sobre esas mismas opciones válidas: lo que
    hicieron otras causas y lo que permite el BPMN, junto con el sustento legal y documental del Harness."""
    validas = [o for o in opciones if o.get("procede") is not False and
               (o.get("grupo") == "fin" or (o.get("decisiva") and o.get("familia") != GENERICA))]
    por_familia: dict[str, dict] = {}
    for o in validas:
        fam = FIN if o.get("grupo") == "fin" else o["familia"]
        if fam != actual and (fam not in por_familia or o["puntaje"] > por_familia[fam]["puntaje"]):
            por_familia[fam] = o
    salen = arcos.get(actual, {})
    total_h = sum(o["puntaje"] for o in por_familia.values())
    total_g = sum(salen[f].prob for f in por_familia if f in salen)
    mejor = max((o["puntaje"] for o in por_familia.values()), default=0.0)
    out = []
    for fam, o in sorted(por_familia.items(), key=lambda kv: -kv[1]["puntaje"]):
        base = salen.get(fam)
        ph = o["puntaje"] / total_h if total_h else 0.0
        p = LAMBDA * (base.prob / total_g if base else 0.0) + (1 - LAMBDA) * ph if total_g else ph
        out.append(Arco(actual, fam, causas=base.causas if base else 0, bpmn=bool(base and base.bpmn),
                        dias=list(base.dias) if base else [], prob=p, sustento=o["puntaje"],
                        actividad=o["actividad"], node_id=o["nodeId"], validado=True,
                        relativo=o["puntaje"] / mejor if mejor else 0.0))
    return out


def search(expand, arcos: dict[str, dict[str, Arco]], inicio: str, criterio: str,
           max_expansiones: int = MAX_EXPANSIONES, max_pasos: int = MAX_PASOS) -> tuple[list[Arco], bool] | None:
    """Búsqueda de costo uniforme sobre prefijos de ruta validados por el Harness.

    expand(prefijo de nodeIds) devuelve las opciones del Harness tras especular ese prefijo. Si el
    presupuesto se agota antes del FIN, la ruta se completa con el grafo (pasos sin validación legal)
    desde el prefijo más prometedor. Devuelve (ruta, completa_con_validacion)."""
    if criterio not in CRITERIOS:
        raise ValueError(f"criterio debe ser uno de {', '.join(CRITERIOS)}")
    tie = itertools.count()
    heap: list = [(0.0, next(tie), inicio, ())]
    rutas: dict[tuple, list[Arco]] = {(): []}
    vistos: set = set()
    expansiones = 0
    expandidos: list[tuple[float, tuple]] = []
    while heap:
        costo, _, fam, prefijo = heapq.heappop(heap)
        ruta = rutas[prefijo]
        if fam == FIN:
            return ruta, True
        firma = (fam, frozenset(e.destino for e in ruta))     # mismo punto del proceso por otro orden
        if firma in vistos or len(ruta) >= max_pasos:
            continue
        vistos.add(firma)
        if expansiones >= max_expansiones:
            heapq.heappush(heap, (costo, next(tie), fam, prefijo))
            break
        expansiones += 1
        if prefijo:
            expandidos.append((costo, prefijo))
        recorridas = {inicio} | {e.destino for e in ruta}
        for e in candidates(arcos, fam, expand(prefijo)):
            if e.destino in recorridas:
                continue
            nuevo = prefijo + (e.node_id,)
            rutas[nuevo] = ruta + [e]
            heapq.heappush(heap, (costo + e.costo(criterio), next(tie), e.destino, nuevo))
    # Presupuesto agotado (o sin salida validada): el prefijo validado más prometedor que el grafo sepa completar.
    pendientes = sorted([(costo, prefijo) for costo, _, _, prefijo in heap if prefijo] + expandidos)
    for costo, prefijo in pendientes:
        ruta = rutas[prefijo]
        resto = _dijkstra(arcos, ruta[-1].destino, criterio, inicio)
        if resto:
            return ruta + resto[1], False
    return None


def same_route(corpus: Corpus, exclude: str, inicio: str, familias: list[str]) -> dict:
    """Cuántas causas reales, desde la misma familia, siguieron exactamente esa ruta, y cuánto se le parece la más cercana."""
    exactas, mejor, comparadas = 0, 0.0, 0
    for name, timeline, done in corpus.timelines:
        if _cid(name) == _cid(exclude):
            continue
        seq = [f for f, _ in _families(timeline)]
        if inicio not in seq:
            continue
        resto = seq[seq.index(inicio) + 1:] + ([FIN] if done else [])
        comparadas += 1
        exactas += resto == familias
        mejor = max(mejor, _lcs_f1(familias, resto))
    # Solo cifras: el juez no ve números ni textos de otras causas.
    return {"causas_comparadas": comparadas, "siguieron_igual": exactas, "similitud_maxima": round(mejor, 3)}


def describe(ruta: list[Arco]) -> dict:
    pasos, prob, dias, supuestos = [], 1.0, 0, 0
    for e in ruta:
        fam = family_by_id(e.destino)
        d, sup = e.duracion
        prob *= e.prob
        dias += d
        supuestos += sup
        pasos.append({
            "familia": e.destino,
            "actividad": "Conclusión del proceso y archivo (evento FIN)" if e.destino == FIN else (e.actividad or fam["nombre"]),
            "articulos": fam.get("articulos") or [],
            "probabilidad": round(e.prob, 3), "sustento_harness": e.sustento,
            "causas": e.causas, "en_bpmn": e.bpmn, "dias": d, "dias_supuesto": sup, "muestras_dias": len(e.dias),
            "nodeId": e.node_id, "validado": e.validado, "depende_de_partes": e.destino in DE_LAS_PARTES,
        })
    return {"pasos": pasos, "probabilidad": round(prob, 6), "respaldo_medio": round(prob ** (1 / len(ruta)), 3) if ruta else None,
            "dias": dias, "actuaciones": len(ruta), "depende_de_partes": any(p["depende_de_partes"] for p in pasos),
            "pasos_con_supuesto": supuestos}
