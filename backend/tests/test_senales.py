"""Señales mínimas de las actuaciones especuladas: llevan los hechos que leen las precondiciones y nada más.

Ejecutar dentro de la imagen:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:2.0 \
        -m unittest discover -s tests -p "test_senales.py" -v
"""

import re
import unittest

from legaltechgov.modulos.harness.dominio.catalogo import DEFAULT_FAMILY, FAMILIES, family_by_id
from legaltechgov.modulos.harness.dominio.fechas import fold
from legaltechgov.modulos.harness.dominio.ranking import ANSWERED_RE, EXPIRED_RE, MONEY_RE, dispositive
from legaltechgov.modulos.harness.dominio.senales import senal


# Una etiqueta del flujo por familia: la señal se elige por la familia de la actividad.
ETIQUETA = {"fin": "FIN DEL PROCESO", "ejecutoria": "EJECUTORIA", "inicio_ejecucion": "INICIO DE EJECUCION",
            "perito_ejecucion": "NOMBRAMIENTO DE PERITO", "mandamiento": "MANDAMIENTO DE EJECUCION",
            "abandono_245": "ABANDONO POR FALTA DE IMPULSO PROCESAL ART. 245", "sentencia_aceptar": "ACEPTAR DEMANDA",
            "sentencia_negar": "NEGAR DEMANDA", "conciliacion": "CONCILIACION TOTAL",
            "acta_audiencia": "ACTA DE AUDIENCIA UNICA (COGEP)", "citacion": "CITACION REALIZADA",
            "convocatoria_sin_contestacion": "CONVOCATORIA AUDIENCIA UNICA POR FALTA DE CONTESTACION",
            "calificacion_contestacion": "CALIFICACION A LA CONTESTACION DE LA DEMANDA",
            "convocatoria": "CONVOCATORIA AUDIENCIA UNICA"}


def indicio(familia: str, texto: str) -> bool:
    f = fold(texto)
    return any(re.search(rx, f) for rx in family_by_id(familia).get("indicios", []))


def s(familia: str, **ctx) -> str:
    return senal({"actividad": ETIQUETA[familia]}, ctx)


class SenalesTest(unittest.TestCase):
    def test_ninguna_vacia_y_sin_citas(self):
        for fam in FAMILIES + [DEFAULT_FAMILY]:
            texto = senal({"actividad": ETIQUETA.get(fam["id"], fam["nombre"])}, {})
            self.assertTrue(texto.strip(), fam["id"])
            self.assertLess(len(texto), 200, fam["id"])                 # una frase, no una providencia
            self.assertNotIn("“", texto)                                 # no cita normas

    def test_sentido_de_la_decision(self):
        self.assertTrue(indicio("sentencia_aceptar", s("sentencia_aceptar")))
        self.assertFalse(indicio("sentencia_negar", s("sentencia_aceptar")))
        self.assertTrue(indicio("sentencia_negar", s("sentencia_negar")))
        self.assertTrue(indicio("conciliacion", s("conciliacion")))
        self.assertTrue(indicio("abandono_245", s("abandono_245")))

    def test_contestacion_y_termino(self):
        en_termino = s("citacion", citacion={"vence": "2022-03-10", "contestacion_en_termino": True})
        vencido = s("citacion", citacion={"vence": "2022-03-10", "vencido": True})
        corriendo = s("citacion", citacion={"vence": "2022-03-10", "vencido": False})
        self.assertTrue(ANSWERED_RE.search(fold(en_termino)))
        self.assertTrue(EXPIRED_RE.search(fold(vencido)) and not ANSWERED_RE.search(fold(vencido)))
        self.assertFalse(ANSWERED_RE.search(fold(corriendo)) or EXPIRED_RE.search(fold(corriendo)))
        # La plantilla anterior decía «no ha dado contestación…» y ANSWERED_RE lo leía como contestada.
        self.assertFalse(ANSWERED_RE.search(fold(s("convocatoria_sin_contestacion"))))

    def test_obligacion_de_la_resolucion_final(self):
        inquilinato = s("sentencia_aceptar", materia="INQUILINATO", asunto="TERMINACIÓN DE CONTRATO DE ARRENDAMIENTO")
        parte = dispositive(fold(inquilinato))
        self.assertTrue(re.search(r"desocup", parte))
        self.assertFalse(MONEY_RE.search(parte))
        self.assertNotIn("desocup", fold(s("sentencia_aceptar", materia="CIVIL", asunto="COBRO DE DINERO")))
        acuerdo = s("conciliacion", acta={"resolucion": "LAS PARTES ARRIBAN A UN ACUERDO: EL DEMANDADO DESOCUPARÁ EL INMUEBLE."})
        self.assertTrue(re.search(r"desocup", dispositive(fold(acuerdo))))
        aviso = s("conciliacion", acta={"resolucion": "ACUERDO DE PAGO. La sentencia motivada se notificará; desocupación no aplica."})
        self.assertNotIn("desocup", fold(aviso))                         # el aviso de notificación no es el acuerdo

    def test_inicio_de_ejecucion_sin_resolucion_final(self):
        # La plantilla anterior fallaba con final=None (AttributeError) y cortaba la ruta del chat.
        self.assertIn("ejecución", s("inicio_ejecucion", final=None, texto_resolucion=""))
        self.assertIn("desocupación", s("inicio_ejecucion", texto_resolucion="se ordena la desocupación del inmueble"))
        self.assertIn("liquidación", s("inicio_ejecucion", texto_resolucion="al pago de USD 500 en cánones"))
        self.assertIn("conciliación", s("inicio_ejecucion", final={"familia": "conciliacion"}))


if __name__ == "__main__":
    unittest.main()
