"""Pertenencia de un componente al dominio de la ontología MALTG (por sus referencias)."""


def _refs_of(svc) -> list:
    """maltg_ref normalizado a lista (el campo admite string o array)."""
    ref = svc.get("maltg_ref", "")
    if isinstance(ref, list):
        return [r for r in ref if r]
    return [ref] if ref else []


def dominio_maltg(svc, onto_ids: set) -> int:
    """1 si el componente está anclado al dominio de la ontología MALTG, 0 si no.

    Criterio: al menos uno de sus `maltg_ref` corresponde a un concepto declarado
    en MALTG_ontology. Un componente sin `maltg_ref`, o cuyos refs no existen en
    la ontología, queda fuera del dominio (0) y se dibuja en gris en el tab 05."""
    refs = _refs_of(svc)
    if not refs:
        return 0
    if not onto_ids:
        return 1              # sin ontología legible no se penaliza al componente
    return 1 if any(r in onto_ids for r in refs) else 0
