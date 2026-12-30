"""Modelo del flujo BPMN de un procedimiento y trayectoria de una causa sobre él.

* Etapas ordenadas (1.1 … 1.6) y actividades «transversales» (catálogo inferior sin etapa).
* Una actividad transversal con el mismo nombre que una actividad de etapa hereda esa etapa
  («por equivalencia»): así una CONCILIACIÓN TOTAL registrada en el catálogo cuenta como 1.4.
* Corte (modo validación): la causa se detiene en la etapa X; las actuaciones posteriores
  quedan ocultas al harness y sirven solo para comparar.
* Continuación (modo 2): se desbloquea la etapa siguiente a la más avanzada alcanzada (la primera, si aún no
  hay ninguna); lo pendiente de la etapa alcanzada sigue disponible (ranking.options_for).
* Eventos FIN: el flujo llega a ellos desde las actividades que concluyen el proceso; una actividad
  conecta con el FIN si ella, u otra con el mismo nombre en el diagrama, tiene un arco hacia el evento.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from legaltechgov.modulos.harness.dominio.catalogo import family_of
from legaltechgov.modulos.harness.dominio.fechas import fold


TERMINAL_LABEL = re.compile(r"^no aplica")


def norm_label(label: str) -> str:
    return re.sub(r"\s+", " ", fold(label or "")).strip()


def stage_number(value: str) -> str:
    """«1.4», «1.4.», «1.4. AUDIENCIA…» → «1.4»."""
    m = re.match(r"\s*(\d+(?:\.\d+)*)", str(value or ""))
    return m.group(1).rstrip(".") if m else ""


@dataclass
class Step:
    seq: int
    fecha: str
    hora: str
    nombre: str
    tipo: str
    node_id: str | None
    node_label: str | None
    stage_idx: int | None
    stage_by: str            # "flujo", "equivalencia" o ""
    family: dict
    raw: dict = field(repr=False, default_factory=dict)

    @property
    def decisive(self) -> bool:
        return bool(self.family.get("decisiva"))

    @property
    def label(self) -> str:
        return self.node_label or self.nombre

    def public(self, model: "ProcessModel") -> dict:
        return {"seq": self.seq, "fecha": self.fecha, "hora": self.hora, "nombre": self.nombre, "tipo": self.tipo,
                "nodeId": self.node_id, "actividad_bpmn": self.node_label,
                "etapa": model.stage_name(self.stage_idx), "etapa_por": self.stage_by or None,
                "familia": self.family["id"], "decisiva": self.decisive, "hipotetica": bool(self.raw.get("_hipotetica"))}


class ProcessModel:
    def __init__(self, workflow: dict):
        self.codigo = workflow.get("codigo", "")
        self.nombre = workflow.get("nombre", "")
        stages = workflow.get("stages") or []
        self.stages = sorted(stages, key=lambda s: [int(x) for x in stage_number(s.get("numero") or s.get("label")).split(".") if x] or [99])
        self.stage_index = {s["id"]: i for i, s in enumerate(self.stages)}
        self.nodes = {n["id"]: n for n in workflow.get("nodes") or [] if n.get("kind") == "activity"}
        self.events = {n["id"]: n for n in workflow.get("nodes") or [] if n.get("kind") != "activity"}
        self.ends = {i for i, n in self.events.items() if str(n.get("eventType") or "").lower() == "end"}
        self.label_ids: dict[str, set[str]] = {}
        for n in self.nodes.values():
            self.label_ids.setdefault(norm_label(n["label"]), set()).add(n["id"])
        self.out: dict[str, list[str]] = {}
        for f in workflow.get("flows") or []:
            self.out.setdefault(f["source"], []).append(f["target"])
        self.by_label: dict[str, int] = {}
        for n in self.nodes.values():
            idx = self.stage_index.get(n.get("stage"))
            if idx is not None:
                self.by_label.setdefault(norm_label(n["label"]), idx)

    # ── etapas ──
    def stage_name(self, idx: int | None) -> str | None:
        return None if idx is None or idx >= len(self.stages) else self.stages[idx].get("label")

    def stage_num(self, idx: int | None) -> str | None:
        return None if idx is None or idx >= len(self.stages) else stage_number(self.stages[idx].get("numero") or self.stages[idx].get("label"))

    def find_stage(self, value: str) -> int | None:
        want = stage_number(value)
        for i, _ in enumerate(self.stages):
            if self.stage_num(i) == want:
                return i
        return None

    def node_stage(self, node_id: str | None) -> tuple[int | None, str]:
        node = self.nodes.get(node_id or "")
        if not node:
            return None, ""
        idx = self.stage_index.get(node.get("stage"))
        if idx is not None:
            return idx, "flujo"
        eq = self.by_label.get(norm_label(node["label"]))
        return (eq, "equivalencia") if eq is not None else (None, "")

    def stage_nodes(self, idx: int) -> list[dict]:
        sid = self.stages[idx]["id"]
        return sorted((n for n in self.nodes.values() if n.get("stage") == sid), key=lambda n: (n["x"], n["y"]))

    def transversal_nodes(self) -> list[dict]:
        """Catálogo inferior: un nodo por nombre, sin eventos «NO APLICA»."""
        seen, out = set(), []
        for n in sorted(self.nodes.values(), key=lambda n: (n["y"], n["x"])):
            key = norm_label(n["label"])
            if n.get("stage") or key in seen or TERMINAL_LABEL.match(key) or not key:
                continue
            seen.add(key)
            out.append(n)
        return out

    def successors(self, node_id: str) -> set[str]:
        return {t for t in self.out.get(node_id, []) if t in self.nodes}

    def ends_from(self, node_id: str | None) -> list[str]:
        """Eventos FIN a los que llega el flujo desde la actividad (o desde otra con su mismo nombre)."""
        node = self.nodes.get(node_id or "")
        if not node:
            return []
        ids = self.label_ids.get(norm_label(node["label"]), {node["id"]})
        return sorted({t for i in ids for t in self.out.get(i, []) if t in self.ends})

    # ── trayectoria de una causa ──
    def trace(self, pasos: list[dict]) -> list[Step]:
        steps = []
        for p in pasos:
            node = self.nodes.get(p.get("nodeId") or "")
            idx, how = self.node_stage(p.get("nodeId"))
            label = node["label"] if node else None
            steps.append(Step(seq=int(p.get("seq") or len(steps) + 1), fecha=str(p.get("FechaProvidencia") or "")[:10],
                              hora=str(p.get("HoraProvidencia") or str(p.get("FechaProvidencia") or "")[11:16]),
                              nombre=str(p.get("NombreProvidencia") or ""), tipo=str(p.get("TipoProvidencia") or ""),
                              node_id=p.get("nodeId") if node else None, node_label=label, stage_idx=idx, stage_by=how,
                              family=family_of(label or p.get("NombreProvidencia") or ""), raw=p))
        return steps

    @staticmethod
    def reached(steps: list[Step]) -> int | None:
        staged = [s.stage_idx for s in steps if s.stage_idx is not None]
        return max(staged) if staged else None

    def cut_at_stage(self, steps: list[Step], idx: int) -> int:
        """Posición del corte: justo antes de la primera actuación decisiva posterior a la etapa ``idx``."""
        q = next((i for i, s in enumerate(steps) if s.stage_idx is not None and s.stage_idx > idx), len(steps))
        last = max((i for i, s in enumerate(steps[:q]) if s.stage_idx is not None and s.stage_idx <= idx), default=-1)
        return next((i for i in range(last + 1, q) if steps[i].decisive), q)

    @staticmethod
    def next_decisive(steps: list[Step], cut: int) -> Step | None:
        return next((s for s in steps[cut:] if s.decisive), None)
