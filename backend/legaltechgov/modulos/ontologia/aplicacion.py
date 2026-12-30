"""Anota cada componente de un gemelo digital con su pertenencia al dominio MALTG."""

from legaltechgov.modulos.ontologia.adaptadores.archivos import onto_node_ids
from legaltechgov.modulos.ontologia.dominio import dominio_maltg


def anotar_dominio_maltg(services, onto_ids=None) -> list:
    """Escribe `dominioMALTG` en cada componente. Idempotente."""
    ids = onto_ids if onto_ids is not None else onto_node_ids()
    for s in services or []:
        s["dominioMALTG"] = dominio_maltg(s, ids)
    return services
