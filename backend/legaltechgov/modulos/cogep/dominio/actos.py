"""Mapeo único para el razonador y su explicación; conserva candidatos y descartes."""

import re

from legaltechgov.modulos.xai.dominio.texto import normalize


MAPPER_VERSION = "keyword-mapper@2.0.0"
NEGATION = re.compile(r"(?:\b(?:falta|ausencia|omision)\s+de|\bsin|\bno\s+(?:se\s+)?(?:presento|consta))\s+(?:(?:la|el|una|un)\s+)?$")


def match_activity(acts: list[dict], name: str, kind: str = "") -> dict:
    text = normalize(f"{name or ''} {kind or ''}")
    candidates, rejected = [], []
    for order, act in enumerate(acts):
        hits = []
        for keyword in act.get("keywords", []):
            term = normalize(str(keyword)).replace(" yo ", " y/o ")
            if not term:
                continue
            for match in re.finditer(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text):
                hit = {"act_id": act["id"], "keyword": keyword, "start": match.start(), "end": match.end()}
                if NEGATION.search(text[:match.start()]):
                    rejected.append({**hit, "reason": "El texto declara la ausencia del acto"})
                else:
                    hits.append(hit)
        if hits:
            best = min(hits, key=lambda h: (h["start"], -(h["end"] - h["start"])))
            candidates.append({**best, "order": order})
    candidates.sort(key=lambda h: (h["start"], -(h["end"] - h["start"]), h["order"]))
    chosen = candidates[0] if candidates else None
    return {"act": acts[chosen["order"]] if chosen else None, "method": MAPPER_VERSION,
            "selected_keyword": chosen["keyword"] if chosen else None,
            "candidates": candidates, "rejected": rejected,
            "ambiguous": len(candidates) > 1}
