"""Skills y Hubs: capacidades declaradas del asistente y un enrutador determinista, sin LLM.

Una *skill* es una capacidad concreta con contrato público: qué responde, con qué ejemplos, qué
fuentes consulta y qué datos necesita (por ejemplo, un artículo o un acto procesal). Un *hub*
agrupa las skills de un mismo dominio (expediente, plazos, normativa, Harness XAI, integridad).

El enrutador elige la skill de una pregunta abierta con tres señales explicables:

* claves   — palabras o prefijos característicos, con peso (lo que antes era una cadena de «if»); una
  clave negativa veta esa lectura («ya terminó» no pregunta por un término procesal);
* semántica — similitud coseno TF-IDF entre la pregunta y los ejemplos de cada skill, tras plegar
  tildes, quitar palabras vacías, normalizar sinónimos a conceptos («ruta», «camino», «trayecto» →
  @ruta) y reducir las palabras a su raíz;
* entidades — si la pregunta menciona lo que la skill necesita (un artículo, un acto procesal).

puntaje = 0,6·claves + 0,4·semántica + 0,3·entidad (0,55 para un acto procesal: la pregunta por un
acto concreto es más precisa que la general). Gana el mayor; en empate, el orden de
registro. Por debajo del umbral no se adivina: se informa y se busca en el expediente y en el
COGEP. Cada respuesta lleva la traza (hub, skill, puntaje y términos que decidieron).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable

from legaltechgov.modulos.harness.dominio.fechas import fold


UMBRAL = 0.2
PESOS = {"claves": 0.6, "semantica": 0.4, "entidad": 0.3}

VACIAS = set("""a al algo alguna alguno algun ante como con cual cuales de del el en es esta este esto fue ha han hay la las le lo
los me mi muy no o para pero por que se si sin sobre su sus te tiene un una uno y ya causa juicio proceso expediente caso dime
quiero saber puedes podrias favor seria sera era son ser estar estan esa ese eso esas esos nos les mas puede pueden debe deben
hacer hace llegar tengo tenemos hasta desde entre cuando donde quien quienes cuanto cuanta cuantos cuantas""".split())

# Conceptos: variantes de una misma idea en el lenguaje del juez y del COGEP.
CONCEPTOS: dict[str, tuple[str, ...]] = {
    "@fin": ("fin", "final", "finales", "finalizar", "finaliza", "finalice", "terminar", "termina", "termine", "terminado",
             "terminacion", "concluir", "concluya", "concluyo", "finalizo", "acabo", "conclusion", "cerrar", "cierre", "acabar", "acabe", "culminar", "evento"),
    "@ruta": ("camino", "caminos", "ruta", "rutas", "trayecto", "recorrido", "secuencia", "itinerario", "estrategia", "pasos"),
    "@optimo": ("optimo", "optima", "optimos", "optimizar", "optimizacion", "mejor", "eficiente", "conveniente", "ideal", "idoneo"),
    "@rapido": ("rapido", "rapida", "rapidamente", "pronto", "antes", "breve", "corto", "corta", "acelerar", "agilizar", "demorar"),
    "@siguiente": ("siguiente", "sigue", "proximo", "proxima", "despues", "luego", "continuar", "continua", "corresponde", "procede"),
    "@plazo": ("plazo", "plazos", "termino", "terminos", "vence", "vencimiento", "vencen"),
    "@retraso": ("incumplido", "incumplidos", "incumplimiento", "incumplimientos", "incumple", "retraso", "retrasos", "atraso",
                 "demora", "demoras", "demoro", "demoraron", "tardo", "tardaron", "mora", "vencido", "vencidos", "tarde",
                 "tardanza"),
    "@partes": ("actor", "actora", "demandado", "demandada", "demandante", "partes", "accionante", "accionado", "litigantes"),
    "@juez": ("juez", "jueza", "judicatura", "juzgado", "juzgador", "tribunal", "unidad", "secretario"),
    "@estado": ("estado", "etapa", "fase", "situacion", "avance", "instancia", "activa", "activo", "vigente"),
    "@doc": ("documento", "documentos", "pdf", "pdfs", "archivos", "escritos", "anexos", "ocr", "evidencia"),
    "@integridad": ("integridad", "blockchain", "fabric", "hash", "huella", "alterado", "alterada", "manipulado", "ledger",
                    "anclaje", "anclado", "inmutable"),
    "@corpus": ("similares", "parecidas", "parecidos", "otras", "otros", "corpus", "casos", "causas", "procesos", "juicios",
                "historico", "estadistica"),
    "@probable": ("probable", "probabilidad", "normalmente", "usualmente", "habitual", "comun", "suelen", "suele", "tipico",
                  "frecuente", "generalmente"),
    "@tiempo": ("tiempo", "tarda", "tardara", "dura", "duracion", "dias", "meses", "falta", "faltan"),
    "@norma": ("articulo", "articulos", "art", "norma", "ley", "cogep", "codigo", "dice", "establece", "regula", "dispone"),
    "@historia": ("historial", "actuaciones", "movimientos", "cronologia", "providencias", "ultima", "primera"),
}
_CONCEPTO = {w: c for c, ws in CONCEPTOS.items() for w in ws}
_SUFIJOS = ("aciones", "iciones", "amiento", "imiento", "acion", "icion", "mente", "ando", "iendo", "ados", "idas",
            "idos", "adas", "ado", "ido", "ada", "ida", "ar", "er", "ir", "es", "s")


@lru_cache(maxsize=8192)
def raiz(word: str) -> str:
    """Raíz ligera: concepto si lo hay; si no, sin sufijos flexivos comunes, a lo sumo 7 letras."""
    if word in _CONCEPTO:
        return _CONCEPTO[word]
    for suf in _SUFIJOS:
        if len(word) - len(suf) >= 4 and word.endswith(suf):
            word = word[: -len(suf)]
            break
    return word[:7]


def palabras(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text or ""))


# «término» (plazo) y «terminó» (concluyó) se escriben igual sin tilde: decide el contexto.
_VERBO_ANTES = {"ya", "se", "cuando", "no", "aun", "todavia", "nunca"}
_VERBO_DESPUES = {"el", "la", "los", "las", "ya", "bien"}


def _sentido(words: list[str], i: int) -> str:
    w = words[i]
    if w == "termino" and ((i and words[i - 1] in _VERBO_ANTES) or (i + 1 < len(words) and words[i + 1] in _VERBO_DESPUES
                                                                   and not (i and words[i - 1] in {"el", "un", "del", "este"}))):
        return "@fin"
    return raiz(w)


def terminos(text: str) -> list[str]:
    words = palabras(text)
    return [_sentido(words, i) for i, w in enumerate(words) if w not in VACIAS or w in _CONCEPTO]


def coincide(patron: str, text: str, words: list[str]) -> bool:
    """«palabra» exacta, «prefijo*» o frase («que hago», «evento fin*») sobre texto plegado."""
    if " " in patron:
        rx = r"\b" + re.escape(patron).replace(r"\*", r"\w*") + (r"" if patron.endswith("*") else r"\b")
        return re.search(rx, text) is not None
    if patron.endswith("*"):
        return any(w.startswith(patron[:-1]) for w in words)
    return patron in words


@dataclass(frozen=True)
class Hub:
    id: str
    nombre: str
    descripcion: str


@dataclass(frozen=True)
class Skill:
    id: str
    hub: str
    nombre: str
    descripcion: str
    ejemplos: tuple[str, ...]
    claves: tuple[tuple[str, float], ...] = ()
    entidad: str | None = None            # dato que la skill aprovecha: «articulo» o «acto»
    requiere_entidad: bool = False        # sin ese dato la skill no aplica
    excluye_entidad: str | None = None    # si la pregunta trae este dato, otra skill es más precisa
    peso_entidad: float = PESOS["entidad"]   # cuánto pesa que la pregunta traiga ese dato
    fuentes: tuple[str, ...] = ()
    run: Callable[..., Any] | None = field(default=None, compare=False, repr=False)

    def public(self) -> dict:
        return {"id": self.id, "hub": self.hub, "nombre": self.nombre, "descripcion": self.descripcion,
                "ejemplos": list(self.ejemplos), "entidad": self.entidad, "fuentes": list(self.fuentes)}


@dataclass
class Eleccion:
    skill: Skill
    puntaje: float
    claves: list[str]
    semantica: float
    entidad: bool
    terminos: list[str]

    def traza(self, hub: Hub | None) -> dict:
        return {"skill": self.skill.id, "nombre": self.skill.nombre, "hub": self.skill.hub,
                "hub_nombre": hub.nombre if hub else self.skill.hub, "puntaje": round(self.puntaje, 3),
                "claves": self.claves, "semantica": round(self.semantica, 3), "entidad": self.entidad,
                "terminos": self.terminos[:6]}


class Registro:
    """Hubs y skills registrados, con el índice TF-IDF de sus ejemplos."""

    def __init__(self, hubs: list[Hub], skills: list[Skill]):
        self.hubs = {h.id: h for h in hubs}
        self.skills = list(skills)
        unknown = {s.hub for s in skills} - set(self.hubs)
        if unknown:
            raise ValueError(f"Skills con hub desconocido: {sorted(unknown)}")
        docs = {s.id: Counter(terminos(" ".join((s.nombre, s.descripcion) + s.ejemplos))) for s in skills}
        n = len(docs)
        df = Counter(t for d in docs.values() for t in d)
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
        self.vec = {sid: self._weigh(d) for sid, d in docs.items()}

    def _weigh(self, tf: Counter) -> dict[str, float]:
        v = {t: (1 + math.log(c)) * self.idf.get(t, 0.0) for t, c in tf.items() if t in self.idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def elegir(self, texto: str, entidades: dict[str, Any] | None = None) -> list[Eleccion]:
        """Skills ordenadas por puntaje (solo las que superan el umbral)."""
        entidades = {k: v for k, v in (entidades or {}).items() if v}
        text = " ".join(palabras(texto))
        words = text.split()
        q = self._weigh(Counter(terminos(texto)))
        out = []
        for orden, s in enumerate(self.skills):
            if s.requiere_entidad and s.entidad not in entidades:
                continue
            if s.excluye_entidad and s.excluye_entidad in entidades:
                continue
            hits = [p for p, _ in s.claves if coincide(p, text, words)]
            pesos = sorted((w for p, w in s.claves if p in hits and w > 0), reverse=True)
            veto = any(w < 0 for p, w in s.claves if p in hits)     # clave negativa: esa lectura no es de esta skill
            claves = 0.0 if veto else min(1.0, (pesos[0] + 0.1 * (len(pesos) - 1)) if pesos else 0.0)
            hits = [p for p in hits if dict(s.claves)[p] > 0]
            v = self.vec[s.id]
            comunes = sorted((t for t in q if t in v), key=lambda t: -q[t] * v[t])
            sem = sum(q[t] * v[t] for t in comunes)
            ent = s.entidad in entidades
            score = PESOS["claves"] * claves + PESOS["semantica"] * sem + (s.peso_entidad if ent else 0.0)
            if score >= UMBRAL:
                out.append((score, -orden, Eleccion(s, score, hits, sem, ent, comunes)))
        out.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [e for *_, e in out]

    def catalogo(self) -> dict:
        return {"hubs": [{"id": h.id, "nombre": h.nombre, "descripcion": h.descripcion,
                          "skills": [s.public() for s in self.skills if s.hub == h.id]} for h in self.hubs.values()],
                "enrutador": {"umbral": UMBRAL, "pesos": PESOS,
                              "metodo": "claves ponderadas + similitud TF-IDF con conceptos y raíces + entidades; sin LLM"}}
