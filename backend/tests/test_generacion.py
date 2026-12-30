"""Pruebas de la redacción por API del Harness XAI, con un cliente simulado (sin red ni costo).

Garantías que se demuestran:
  · cero llamadas al elegir, verificar o continuar; una por clic de generar; ninguna al repetir;
    un doble clic simultáneo produce una sola llamada;
  · en Verificar nada posterior al corte llega al modelo (canarios en lo oculto);
  · lo que sale va seudonimizado y la hoja lo restaura;
  · la petición real no fija temperatura ni razonamiento, pide salida estructurada y activa el respaldo;
  · sin clave la aplicación responde con una explicación y la clave nunca se expone.

Ejecutar dentro de la imagen:
    docker run --rm -v ./backend:/app:ro --entrypoint python legaltechgov/pilot:2.0 -m unittest discover -s tests
"""

import json
import os
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from legaltechgov.modulos.cogep.dominio.actos import match_activity
from legaltechgov.modulos.harness.adaptadores import redactores
from legaltechgov.modulos.harness.adaptadores.anthropic import BETA_RESPALDO, ClienteAnthropic
from legaltechgov.modulos.harness.adaptadores.simulado import ClienteSimulado
from legaltechgov.modulos.harness.aplicacion import redaccion, servicio as H
from legaltechgov.modulos.harness.dominio import confianza, norma, verificacion
from legaltechgov.modulos.harness.dominio.sanear import sanear
from legaltechgov.modulos.harness.dominio.seudonimos import Seudonimos, cedula_valida, marcadores
from legaltechgov.modulos.harness.puertos import RedaccionError, Respuesta
from legaltechgov.modulos.xai.aplicacion.indice_legal import Article, LegalIndex


def bdays(a: datetime, b: datetime) -> int:
    n, cur = 0, a.date()
    while cur < b.date():
        cur += timedelta(days=1)
        n += cur.weekday() < 5
    return n


def node(nid, label, stage=None, x=0, y=0):
    return {"id": nid, "kind": "activity", "label": label, "x": x, "y": y, "w": 10, "h": 10, "stage": stage}


WORKFLOW = {
    "codigo": "141 SUMARIO", "nombre": "SUMARIO",
    "stages": [{"id": "g3", "label": "1.3. CALIFICACIÓN", "numero": "1.3.", "x": 300},
               {"id": "g4", "label": "1.4. AUDIENCIA Y DECISION", "numero": "1.4.", "x": 400},
               {"id": "g5", "label": "1.5. EJECUTORIA", "numero": "1.5.", "x": 500},
               {"id": "g6", "label": "1.6. EJECUCION", "numero": "1.6.", "x": 600}],
    "nodes": [node("conv", "CONVOCATORIA AUDIENCIA UNICA", "g3"), node("acta", "ACTA DE AUDIENCIA UNICA (COGEP)", "g4"),
              node("acep", "ACEPTAR DEMANDA", "g4", 10), node("ejec", "EJECUTORIA", "g5"),
              node("inic", "INICIO DE EJECUCION", "g6"), node("mand", "MANDAMIENTO DE EJECUCION", "g6", 5),
              node("aban", "ABANDONO POR FALTA DE IMPULSO PROCESAL ART. 245", None, 10, 900)],
    "flows": [{"source": "conv", "target": "acta"}, {"source": "acta", "target": "acep"}, {"source": "acep", "target": "ejec"},
              {"source": "ejec", "target": "inic"}, {"source": "inic", "target": "mand"}],
}


def paso(seq, fecha, nombre, node_id, tipo="AUTO DE SUSTANCIACION", texto=None):
    return {"seq": seq, "FechaProvidencia": f"{fecha} 10:00:00", "NombreProvidencia": nombre, "TipoProvidencia": tipo,
            "nodeId": node_id, "IdGrafoFlujoEstructura": f"141-{node_id}", "IdProvidencia": 1000 + seq,
            "Login": "login.canario", "ProvidenciaTexto": texto,
            "Providencia": f"<p style=\"color:red;text-align:center\">{texto or ''}</p><script>alert(1)</script>"}


PARTES = ("UNIDAD JUDICIAL CIVIL CUENCA. Cuenca, martes 1 de marzo del 2022. Juicio No. 01333-2022-00577. "
          "VISTOS: En la demanda propuesta por Juan Carlos Pérez Loja en contra de María Elena Vaca Mejía, con cédula "
          "de ciudadanía 0102030405, domiciliada en la calle Bolívar y Sucre; correo maria.vaca@ejemplo.com, teléfono "
          "0991234567. Se convoca a las partes a audiencia única para el 1 de abril del 2022 a las 10h00, "
          "conforme el artículo 333 del COGEP. PRE-ANTECEDENTE-OK. Notifíquese.\nAb. Ana Lucía Torres Ríos\nJUEZA")

CASE = [paso(1, "2022-03-01", "CONVOCATORIA AUDIENCIA UNICA", "conv", texto=PARTES),
        paso(2, "2022-04-01", "Acta Resumen", "acta", "ACTA", texto="ACTA RESUMEN CANARIO-ACTA " + "audiencia " * 20),
        paso(3, "2022-04-05", "SENTENCIA Y/O RESOLUCION", "acep", "RESOLUCION",
             texto="CANARIO-SENTENCIA se acepta la demanda " + "motivación " * 30),
        paso(4, "2022-04-25", "RAZON DE EJECUTORIA", "ejec", "RAZON",
             texto="RAZÓN: siento como tal que la sentencia se encuentra ejecutoriada. CANARIO-RAZON " + "x " * 30)]
F = "01333202200577.json"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        folder = root / "01333202200577"
        folder.mkdir()
        # Documento sin vínculo fechado el mismo día de la decisión real: no debe llegar al modelo en Verificar.
        (folder / "ESCRITO SIN VINCULO.txt").write_text(
            "Juicio No. 01333-2022-00577\nUNIDAD JUDICIAL CIVIL CUENCA. Cuenca, viernes 1 de abril del 2022, a las 15h00.\n"
            "CANARIO-DOC-MISMO-DIA " + "texto " * 30, encoding="utf-8")
        data = {"juicio": "01333202200577", "cabecera": {"Estado": "ESTADO-CANARIO"}, "pasos": CASE}
        (root / F).write_text(json.dumps(data), encoding="utf-8")
        self.sim = ClienteSimulado()
        self.deps = H.Deps(cases_dir=root, kb={"actos": []}, workflow_for=lambda code: WORKFLOW,
                           load_case=lambda f: json.loads((root / f).read_text(encoding="utf-8")),
                           list_cases=lambda: [F], business_days=bdays, match_activity=match_activity,
                           today=lambda: date(2022, 9, 1), redactor=self.sim, ia=redaccion.configuracion({}))

    def tearDown(self):
        self.tmp.cleanup()


class LlamadasTest(Base):
    def test_cero_llamadas_al_elegir_verificar_y_continuar(self):
        self.deps.elegir_redactor = mock.Mock(side_effect=AssertionError("no debe pedirse un redactor"))
        with mock.patch.object(redactores, "ClienteAnthropic", side_effect=AssertionError("no debe crearse")):
            H.case_overview(self.deps, F)
            H.options(self.deps, F, "validacion", "seq:1")
            H.options(self.deps, F, "validacion", "seq:2")
            H.options(self.deps, F, "continuacion")
            H.options(self.deps, F, "continuacion", ruta="inic")
            H.evaluate(self.deps, [F])
            H.warm(self.deps)
            H.real_document(self.deps, F, 1)
            H.preview(self.deps, F, "validacion", "acta", "seq:1")
            H.status(self.deps)
        self.assertEqual(self.sim.llamadas, 0)

    def test_una_llamada_por_clic_y_ninguna_al_repetir(self):
        a = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertFalse(a["desde_cache"])
        self.assertEqual(self.sim.llamadas, 1)
        b = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertTrue(b["desde_cache"])
        self.assertEqual((b["id"], b["documento"]), (a["id"], a["documento"]))
        self.assertEqual(self.sim.llamadas, 1)
        H.generate(self.deps, F, "validacion", "acep", "seq:1", confirmar=True)   # otra actividad: otra llamada
        self.assertEqual(self.sim.llamadas, 2)
        H.options(self.deps, F, "validacion", "seq:1")                          # volver a elegir no gasta
        self.assertEqual(self.sim.llamadas, 2)

    def test_un_borrador_simulado_no_se_sirve_en_modo_api(self):
        sim = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        real = mock.Mock(modo="api")
        real.generar.return_value = Respuesta(
            datos={"documento": "ACTA RESUMEN real", "articulos_citados": [], "datos_faltantes": []},
            modelo="claude-sonnet-5-6", stop_reason="end_turn", uso={"input_tokens": 10, "output_tokens": 5})
        self.deps.redactor, self.deps.ia = real, redaccion.configuracion({"HARNESS_IA_MODO": "api", "ANTHROPIC_API_KEY": "x"})
        api = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertNotEqual(api["id"], sim["id"])
        self.assertFalse(api["desde_cache"])
        self.assertFalse(api["simulado"])
        self.assertEqual(real.generar.call_count, 1)

    def test_doble_clic_simultaneo_una_sola_llamada(self):
        class Lento(ClienteSimulado):
            def generar(self, **kw):
                time.sleep(0.4)
                return super().generar(**kw)
        self.deps.redactor = lento = Lento()
        out, errores = [], []

        def clic():
            try:
                out.append(H.generate(self.deps, F, "validacion", "acta", "seq:1")["id"])
            except Exception as exc:       # pragma: no cover
                errores.append(exc)
        hilos = [threading.Thread(target=clic) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(errores, [])
        self.assertEqual(lento.llamadas, 1)
        self.assertEqual(len(set(out)), 1)

    def test_no_procedente_pide_confirmacion_sin_gastar(self):
        opts = H.options(self.deps, F, "validacion", "seq:1", limit=400)
        bloqueada = next(o for o in opts["opciones"] if o["procede"] is False and o["grupo"] == "etapa")
        with self.assertRaises(H.HarnessError) as err:
            H.generate(self.deps, F, "validacion", bloqueada["nodeId"], "seq:1")
        self.assertEqual(err.exception.estado, 409)
        self.assertTrue(err.exception.detalle["requiere_confirmacion"])
        self.assertTrue(all(m["articulo"] for m in err.exception.detalle["motivos"]))
        self.assertEqual(self.sim.llamadas, 0)
        H.generate(self.deps, F, "validacion", bloqueada["nodeId"], "seq:1", confirmar=True)
        self.assertEqual(self.sim.llamadas, 1)

    def test_actividad_posterior_se_elige_con_confirmacion(self):
        opts = H.options(self.deps, F, "validacion", "seq:1", posteriores=True)
        post = {o["nodeId"]: o for o in opts["posteriores"]}
        self.assertTrue({"ejec", "inic", "mand"} <= set(post))                   # etapas 1.5 y 1.6
        self.assertNotIn("acta", post)                                         # la desbloqueada va en opciones
        regla = post["inic"]["precondiciones"][0]
        self.assertEqual((regla["id"], regla["cumple"], regla["articulo"]), ("orden_flujo", False, "Art. 333"))
        self.assertNotIn("posteriores", H.options(self.deps, F, "validacion", "seq:1"))   # el chat no las recibe
        with self.assertRaises(H.HarnessError) as err:
            H.generate(self.deps, F, "validacion", "inic", "seq:1")
        self.assertEqual(err.exception.estado, 409)
        self.assertEqual(err.exception.detalle["motivos"][0]["articulo"], "Art. 333")
        self.assertEqual(self.sim.llamadas, 0)
        res = H.generate(self.deps, F, "validacion", "inic", "seq:1", confirmar=True)
        etapas = res["camino"]["bloques"]["etapas"]
        self.assertEqual([e["numero"] for e in etapas if e["actual"]], ["1.4"])       # donde está el proceso
        self.assertEqual([e["numero"] for e in etapas if e["elegida"]], ["1.6"])      # la actividad elegida
        self.assertEqual(self.sim.llamadas, 1)

    def test_transversal_es_informativa(self):
        with self.assertRaises(H.HarnessError):
            H.generate(self.deps, F, "continuacion", "aban")
        self.assertEqual(self.sim.llamadas, 0)


class SinFugaTest(Base):
    def test_verificar_no_envia_nada_posterior_al_corte(self):
        H.generate(self.deps, F, "validacion", "acta", "seq:1")
        enviado = self.sim.mensajes[-1]
        self.assertIn("PRE-ANTECEDENTE", enviado)                      # lo anterior al corte sí va
        for canario in ("CANARIO-ACTA", "CANARIO-SENTENCIA", "CANARIO-RAZON", "CANARIO-DOC-MISMO-DIA",
                        "login.canario", "ESTADO-CANARIO", "RESOLUCION", "RAZON DE EJECUTORIA"):
            self.assertNotIn(canario, enviado, canario)
        vista = H.preview(self.deps, F, "validacion", "acta", "seq:1")
        self.assertEqual(vista["mensaje"], enviado)                    # la vista previa es exactamente lo enviado
        self.assertNotIn("CANARIO", vista["mensaje"] + vista["sistema"])

    def test_la_prueba_no_es_vacia_en_continuar(self):
        H.generate(self.deps, F, "continuacion", "inic")
        enviado = self.sim.mensajes[-1]
        self.assertIn("CANARIO-SENTENCIA", enviado)                    # sin corte, la causa completa es antecedente
        self.assertNotIn("login.canario", enviado)                     # Login y Estado nunca salen
        self.assertNotIn("ESTADO-CANARIO", enviado)

    def test_hoja_muestra_la_real_solo_despues_de_generar(self):
        res = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertIn("CANARIO-ACTA", res["real"]["texto"])
        self.assertNotIn("<script", res["real"]["html"])
        self.assertFalse(res["real"]["difiere"])
        otra = H.generate(self.deps, F, "validacion", "acep", "seq:1", confirmar=True)
        self.assertTrue(otra["real"]["difiere"])
        self.assertIn("ACTA", otra["real"]["actividad_real"])


class SeudonimosTest(Base):
    def test_lo_que_sale_va_seudonimizado_y_la_hoja_lo_restaura(self):
        res = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        enviado = self.sim.mensajes[-1]
        for dato in ("Pérez Loja", "Vaca Mejía", "Torres Ríos", "0102030405", "maria.vaca@ejemplo.com", "0991234567",
                     "Bolívar y Sucre", "01333-2022-00577"):
            self.assertNotIn(dato, enviado, dato)
        self.assertRegex(enviado, r"PERSONA_\d")
        self.assertRegex(enviado, r"CEDULA_\d|IDENTIFICADOR_\d")
        self.assertNotRegex(res["documento"], r"\b(?:PERSONA|JUICIO)_\d+\b")    # restaurado en pantalla
        evid = " ".join(r["evidencia"] or "" for r in res["camino"]["requisitos"])
        self.assertTrue(evid)
        self.assertNotRegex(evid, r"(?i)\b(?:persona|juicio)_\d+\b")             # la evidencia también
        self.assertRegex(evid, r"[A-ZÁÉÍÓÚÑ]")                                  # cortada del texto original, no del plegado
        self.assertGreaterEqual(res["seudonimizacion"].get("PERSONA", 0), 3)

    def test_capas_de_deteccion(self):
        ced = next(f"01020304{d}{e}" for d in range(10) for e in range(10) if cedula_valida(f"01020304{d}{e}"))
        s = Seudonimos()
        textos = [f"La demanda propuesta por Segundo Leonidad Calle Rodríguez en contra de Miriam Janeth Vaca Mejía, "
                  f"cédula {ced}, correo mjv@ejemplo.com, celular 0987654321, domiciliada en la calle Larga y Benigno Malo.",
                  "PROCESO QUE SIGUE: LEONIDAS CALLE RODRIGUEZ CONTRA VACA MEJIA MIRIAM JANETH. Comparece el señor Calle.",
                  "Según el CONTRATO DE ARRENDAMIENTO, la parte actora ACLARE la demanda. Actúa la Ab. Shasmín Elena Escobar Minaya."]
        s.aprender(textos)
        a, b, c = (s.aplicar(t) for t in textos)
        self.assertNotIn("Leonidad", a)
        self.assertNotIn("Calle Rodríguez", a)                     # «Calle» como apellido, no como dirección
        self.assertNotIn(ced, a)
        self.assertNotIn("mjv@ejemplo.com", a)
        self.assertNotIn("0987654321", a)
        self.assertNotIn("Larga y Benigno", a)
        p1 = s.persona("Segundo Leonidad Calle Rodríguez")
        p2 = s.persona("Miriam Janeth Vaca Mejía")
        self.assertIn(p1, b)                                       # mayúsculas y una letra distinta: misma persona
        self.assertIn(p2, b)                                       # apellidos primero: misma persona
        self.assertNotIn("LEONIDAS", b)
        self.assertNotIn("señor Calle", b)                         # apellido suelto tras un título
        self.assertIn("CONTRATO DE ARRENDAMIENTO", c)               # no son nombres
        self.assertIn("ACLARE", c)
        self.assertNotIn("Escobar", c)
        self.assertEqual(s.restaurar(f"{p2} y {p1}"), "Miriam Janeth Vaca Mejía y Segundo Leonidad Calle Rodríguez")
        self.assertEqual(marcadores(s.restaurar("PERSONA_99 y " + p1)), ["PERSONA_99"])   # sin dato que restaurar

    def test_sin_disparador_y_falsos_positivos(self):
        s = Seudonimos()
        textos = ["La receta está a nombre de quien cuyo nombre es Emilia Lizbeth Cevallos Valverde, menor de edad.",
                  "Considere la autorización a los abogados Jose Portugal Suárez y a Jennifer Muñoz Zurita.",
                  "AL NO ENCONTRARSE PRESENTE LA PARTE DEMANDADA NO ES POSIBLE CUMPLIR CON EL MANDATO LEGAL; "
                  "LA PARTE ACTORA A PRACTICADO PRUEBA DOCUMENTAL; EL SEÑOR JUEZ APRUEBA DICHO ACUERDO; ENTREGAR A SU "
                  "LEGITIMO PROPIETARIO, SE DISPONE EL PAGO DE PENSIONES LOCATIVAS.",
                  "Remito a la Señora Responsable de Sorteo de Causas. Aparece como propietario SM-SAN MATEO.",
                  "Excepciones previas presentadas Presentada Resuelta Impugnada. Ciudad de Santiago de Guayaquil."]
        s.aprender(textos)
        a, b, c, d, e = (s.aplicar(t) for t in textos)
        for fuga in ("Emilia", "Cevallos Valverde", "Jose Portugal", "Jennifer", "Zurita"):
            self.assertNotIn(fuga, a + b, fuga)
        for frase in ("POSIBLE CUMPLIR", "PRACTICADO PRUEBA DOCUMENTAL", "JUEZ APRUEBA", "PAGO DE PENSIONES LOCATIVAS"):
            self.assertIn(frase, c, frase)                 # no son personas
        self.assertIn("Señora Responsable", d)
        self.assertNotIn("MATEO", d)                       # la razón social con guion se reemplaza entera
        self.assertIn("Presentada Resuelta Impugnada", e)
        self.assertIn("Santiago de Guayaquil", e)

    def test_cabecera_completa_el_nombre(self):
        res = H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertNotIn("Vaca", self.sim.mensajes[-1])
        self.assertIn("María Elena Vaca Mejía", res["documento"] + json.dumps(res["camino"], ensure_ascii=False))

    def test_ejemplos_de_otras_causas_sin_restauracion(self):
        s = Seudonimos(generico=True)
        t = "Expide esta providencia Ab. Danny Castro Mendoza, Juez. Cédula 0102030405."
        s.aprender([t])
        out = s.aplicar(t)
        self.assertIn("N.N.", out)
        self.assertNotIn("Castro", out)
        self.assertNotIn("0102030405", out)
        self.assertNotRegex(out, r"PERSONA_\d")


class ClienteAnthropicTest(unittest.TestCase):
    def _cliente(self, stop="end_turn", texto='{"documento": "VISTOS: …", "articulos_citados": [], "datos_faltantes": []}'):
        llamadas = []

        class Stream:
            def __init__(self, kw):
                llamadas.append(kw)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                return SimpleNamespace(
                    model=llamadas[-1]["model"], stop_reason=stop, stop_details=SimpleNamespace(category="cyber"),
                    content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=texto)],
                    usage=SimpleNamespace(input_tokens=1200, output_tokens=300, cache_read_input_tokens=0,
                                          cache_creation_input_tokens=900))

        class Falso:
            def __init__(self, **kw):
                self.beta = SimpleNamespace(messages=SimpleNamespace(stream=lambda **k: Stream(k)))
        with mock.patch("anthropic.Anthropic", Falso):
            cliente = ClienteAnthropic("clave-de-prueba")
        return cliente, llamadas

    def _generar(self, cliente):
        return cliente.generar(modelo="claude-sonnet-5-6", esfuerzo="medium", sistema=redaccion.INSTRUCCIONES,
                               mensaje="<tarea>\n{}\n</tarea>", esquema=redaccion.ESQUEMA, max_tokens=32000)

    def test_forma_de_la_peticion(self):
        cliente, llamadas = self._cliente()
        r = self._generar(cliente)
        kw = llamadas[0]
        self.assertNotIn("temperature", kw)
        self.assertNotIn("thinking", kw)
        self.assertNotIn("tool_choice", kw)
        self.assertEqual(kw["output_config"]["effort"], "medium")
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(kw["fallbacks"], "default")
        self.assertIn(BETA_RESPALDO, kw["betas"])
        self.assertEqual(kw["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(r.datos["documento"], "VISTOS: …")             # lee el bloque de texto, no el de razonamiento
        self.assertEqual(r.uso["input_tokens"], 1200)

    def test_rechazo_y_limite(self):
        cliente, _ = self._cliente(stop="refusal")
        with self.assertRaises(RedaccionError) as err:
            self._generar(cliente)
        self.assertEqual(err.exception.codigo, "rechazo")
        cliente, _ = self._cliente(stop="max_tokens")
        with self.assertRaises(RedaccionError) as err:
            self._generar(cliente)
        self.assertEqual(err.exception.codigo, "incompleta")
        cliente, _ = self._cliente(stop="schema_enforcement_failed")
        with self.assertRaises(RedaccionError) as err:
            self._generar(cliente)
        self.assertEqual(err.exception.codigo, "esquema")

    def test_esquema_sin_palabras_no_admitidas(self):
        texto = json.dumps(redaccion.ESQUEMA)
        for palabra in ("nullable", "minLength", "maxLength", "pattern", "format\": \"date"):
            self.assertNotIn(palabra, texto)
        self.assertFalse(redaccion.ESQUEMA["additionalProperties"])


class SinClaveTest(Base):
    def test_modo_api_sin_clave_explica_y_no_expone(self):
        self.deps.redactor, self.deps.elegir_redactor = None, redactores.cliente_por_defecto
        self.deps.ia = redaccion.configuracion({"HARNESS_IA_MODO": "api"})
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            estado = H.status(self.deps)["ia"]
            self.assertFalse(estado["listo"])
            self.assertIn("ANTHROPIC_API_KEY", estado["falta"])
            with self.assertRaises(H.HarnessError) as err:
                H.generate(self.deps, F, "validacion", "acta", "seq:1")
            self.assertEqual((err.exception.estado, err.exception.detalle["codigo"]), (503, "sin_clave"))
        cfg = redaccion.configuracion({"HARNESS_IA_MODO": "api", "ANTHROPIC_API_KEY": "sk-ant-secreta-123"})
        self.assertNotIn("sk-ant", json.dumps(redaccion.estado_publico(cfg)))
        self.assertTrue(redaccion.estado_publico(cfg)["listo"])

    def test_el_redactor_llega_por_el_puerto(self):
        # Sin redactor fijo ni selector, la aplicación no elige uno por su cuenta: lo decide la composición.
        self.deps.redactor = None
        with self.assertRaises(H.HarnessError) as err:
            H.generate(self.deps, F, "validacion", "acta", "seq:1")
        self.assertEqual((err.exception.estado, err.exception.detalle["codigo"]), (503, "sin_redactor"))
        self.assertIs(redactores.cliente_por_defecto(redaccion.configuracion({})), redactores.SIMULADO)

    def test_configuracion_por_defecto(self):
        cfg = redaccion.configuracion({})
        self.assertEqual(cfg["modo"], "simulado")
        self.assertEqual(redaccion.parametros(cfg, "auto")["modelo"], "claude-sonnet-5-6")
        self.assertEqual(redaccion.parametros(cfg, "razon")["esfuerzo"], "medium")
        self.assertEqual(redaccion.parametros(cfg, "sentencia")["modelo"], "claude-opus-5-6")
        self.assertEqual(redaccion.parametros(cfg, "sentencia")["esfuerzo"], "high")
        cfg = redaccion.configuracion({"HARNESS_IA_ESFUERZO_AUTO": "altísimo"})
        self.assertEqual(redaccion.parametros(cfg, "auto")["esfuerzo"], "medium")   # valor inválido: el de omisión
        cfg = redaccion.configuracion({"HARNESS_IA_MAX_TOKENS_AUTO": "48000", "HARNESS_IA_MAX_TOKENS_SENTENCIA": ""})
        self.assertEqual((redaccion.parametros(cfg, "auto")["max_tokens"], redaccion.parametros(cfg, "sentencia")["max_tokens"]),
                         (48000, 64000))

    def test_basta_con_la_clave(self):
        # Sin HARNESS_IA_MODO: la clave decide. Con «simulado» explícito no se llama aunque haya clave.
        casos = [({}, "simulado", True), ({"ANTHROPIC_API_KEY": "  "}, "simulado", True),
                 ({"ANTHROPIC_API_KEY": "sk-x"}, "api", True), ({"HARNESS_IA_MODO": "auto", "ANTHROPIC_API_KEY": "sk-x"}, "api", True),
                 ({"HARNESS_IA_MODO": "simulado", "ANTHROPIC_API_KEY": "sk-x"}, "simulado", False),
                 ({"HARNESS_IA_MODO": " API "}, "api", False),
                 ({"HARNESS_IA_MODO": "otro", "ANTHROPIC_API_KEY": "sk-x"}, "simulado", False)]
        for env, modo, automatico in casos:
            cfg = redaccion.configuracion(env)
            self.assertEqual((cfg["modo"], cfg["automatico"]), (modo, automatico), env)
            self.assertEqual(redaccion.estado_publico(cfg)["automatico"], automatico)
        listo = redaccion.estado_publico(redaccion.configuracion({"ANTHROPIC_API_KEY": "sk-ant-secreta-123"}))
        self.assertTrue(listo["listo"])
        self.assertNotIn("sk-ant", json.dumps(listo))
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-prueba-sin-red"}):
            self.assertIsInstance(redactores.cliente_por_defecto(redaccion.configuracion()), ClienteAnthropic)   # sin red: solo se construye


class ClienteAnthropicHttpTest(unittest.TestCase):
    """El adaptador real con el SDK real y un transporte HTTP en memoria: la petición que saldría y su lectura."""

    def setUp(self):
        try:
            import httpx2
        except ImportError:                                    # el SDK 2.x trae httpx2; sin él no hay SDK que probar
            self.skipTest("httpx2 no disponible")
        import anthropic
        self.peticiones, self.respuesta = [], None
        real = anthropic.Anthropic

        def manejador(req):
            self.peticiones.append(req)
            return self.respuesta(req)

        fabrica = lambda **kw: real(**kw, http_client=httpx2.Client(transport=httpx2.MockTransport(manejador)))
        with mock.patch("anthropic.Anthropic", fabrica):
            self.cliente = ClienteAnthropic("sk-ant-prueba-sin-red")
        self.httpx2 = httpx2

    def _sse(self, stop="end_turn", texto='{"documento": "VISTOS: …", "articulos_citados": [], "datos_faltantes": []}', error=False):
        ev = [{"type": "message_start", "message": {"id": "msg_x", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
                                                    "content": [], "stop_reason": None, "stop_sequence": None,
                                                    "usage": {"input_tokens": 1200, "output_tokens": 1}}},
              {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
              {"type": "content_block_stop", "index": 0},
              {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
              {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": texto}}]
        ev += ([{"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}] if error else
               [{"type": "content_block_stop", "index": 1},
                {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 300}},
                {"type": "message_stop"}])
        cuerpo = "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in ev).encode()
        return lambda req: self.httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=cuerpo)

    def _generar(self):
        return self.cliente.generar(modelo="claude-sonnet-5-6", esfuerzo="medium", sistema=redaccion.INSTRUCCIONES,
                                    mensaje="<tarea>\n{}\n</tarea>", esquema=redaccion.ESQUEMA, max_tokens=32000)

    def test_peticion_en_el_cable(self):
        self.respuesta = self._sse()
        r = self._generar()
        req = self.peticiones[0]
        cuerpo = json.loads(req.content)
        self.assertEqual((req.method, req.url.path), ("POST", "/v1/messages"))
        self.assertIn(BETA_RESPALDO, req.headers["anthropic-beta"])
        self.assertTrue(cuerpo["stream"])
        self.assertEqual(cuerpo["fallbacks"], "default")
        self.assertEqual(cuerpo["output_config"]["format"]["schema"], redaccion.ESQUEMA)
        self.assertFalse({"temperature", "top_p", "top_k", "thinking", "tool_choice"} & set(cuerpo))
        self.assertEqual((r.datos["documento"], r.modelo, r.uso["output_tokens"]), ("VISTOS: …", "claude-sonnet-5-6", 300))

    def test_errores_traducidos(self):
        def http(codigo, tipo):
            return lambda req: self.httpx2.Response(codigo, json={"type": "error", "error": {"type": tipo, "message": "detalle de la API"}})
        for respuesta, codigo in [(http(401, "authentication_error"), "clave_invalida"), (http(404, "not_found_error"), "modelo_inexistente"),
                                  (http(400, "invalid_request_error"), "solicitud_rechazada"),
                                  (self._sse(error=True), "error_api"), (self._sse(stop="refusal", texto=""), "rechazo")]:
            self.respuesta = respuesta
            with self.assertRaises(RedaccionError) as err:
                self._generar()
            self.assertEqual(err.exception.codigo, codigo)
        self.respuesta = self._sse(error=True)
        with self.assertRaises(RedaccionError) as err:
            self._generar()
        self.assertIn("interrumpió la respuesta (Overloaded)", err.exception.mensaje)


class RutaAceptadaTest(Base):
    def test_providencia_aceptada_es_antecedente_sin_llamar(self):
        g = H.generate(self.deps, F, "continuacion", "inic")
        self.assertEqual(g["paso"], 1)
        opts = H.options(self.deps, F, "continuacion", ruta="inic", aceptadas=f"1:{g['id']}")
        self.assertTrue(opts["ruta"][0]["aceptada"])
        self.assertEqual(self.sim.llamadas, 1)                          # reconstruir la ruta no llama
        H.generate(self.deps, F, "continuacion", "mand", ruta="inic", aceptadas=f"1:{g['id']}")
        self.assertIn("SIMULADO", self.sim.mensajes[-1].split("<expediente>")[1])   # el texto aceptado es antecedente
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, F, "continuacion", ruta="mand", aceptadas=f"1:{g['id']}")

    def test_posterior_confirmada_y_aceptada_entra_a_la_ruta(self):
        data = {"juicio": "01333202200577", "cabecera": {}, "pasos": CASE[:2]}      # la causa llegó a 1.4
        self.deps.load_case = lambda f: json.loads(json.dumps(data))
        opts = H.options(self.deps, F, "continuacion", posteriores=True)
        self.assertIn("inic", {o["nodeId"] for o in opts["posteriores"]})            # 1.6, fuera del orden
        with self.assertRaises(H.HarnessError):
            H.options(self.deps, F, "continuacion", ruta="inic")                     # sin aceptar: bloqueada
        g = H.generate(self.deps, F, "continuacion", "inic", confirmar=True)
        opts = H.options(self.deps, F, "continuacion", ruta="inic", aceptadas=f"1:{g['id']}")
        self.assertTrue(opts["ruta"][0]["aceptada"] and opts["ruta"][0]["confirmada"])
        self.assertEqual(opts["etapa_corte"], "1.6. EJECUCION")
        self.assertEqual(self.sim.llamadas, 1)


IDX = LegalIndex(source="cogep.pdf", source_hash="x", articles=[
    Article(90, "", "Contenido general de sentencias y autos",
            "(Reformado por el Art. 1 de la Ley s/n, R.O. 68-3S, 26-VI-2025).- Además del contenido especial, todo "
            "pronunciamiento judicial escrito\ndeberá contener:\n1. La mención de la o del juzgador.\n2. La fecha y lugar.\n"
            "Nota: Mediante la Res. 07-2024 (R.O. 554-2S, 9-V-2024) se interpreta.\nCapítulo VII\nSENTENCIAS EXTRANJERAS",
            39, ((0, 39),)),
    Article(333, "", "Procedimiento", "El procedimiento sumario se rige por estas reglas:\n1. No procede la reforma.\n"
            "3. (Sustituido por el Art. 41 de la Ley s/n, R.O. 517-S, 26-VI-2019).- La audiencia única.", 122, ((0, 122),)),
])


class NormaYVerificacionTest(unittest.TestCase):
    def test_texto_oficial_limpio_y_reformas(self):
        a = norma.articulo(IDX, "Art. 90 num. 2")
        self.assertTrue(a["texto"].startswith("Además del contenido especial"))
        self.assertIn("1. La mención", a["texto"])
        self.assertNotIn("Capítulo", a["texto"])
        self.assertNotIn("SENTENCIAS EXTRANJERAS", a["texto"])
        self.assertTrue(a["notas"][0].startswith("Nota:"))
        self.assertEqual(a["reformas"], ["2025-06-26"])
        self.assertEqual(norma.reformas_posteriores(a, "2024-05-02"), ["2025-06-26"])
        self.assertEqual(norma.reformas_posteriores(a, "2025-07-01"), [])
        b = norma.articulo(IDX, "Art. 333")                       # la reforma de un numeral también cuenta
        self.assertEqual(b["reformas"], ["2019-06-26"])
        self.assertIn("(Sustituido", b["texto"])

    def test_clases_y_articulos_entregados(self):
        self.assertEqual(norma.clase_documento("RESOLUCION", "ACEPTAR DEMANDA"), "sentencia")
        self.assertEqual(norma.clase_documento("RAZON", "EJECUTORIA"), "razon")
        self.assertEqual(norma.clase_documento("AUTO DE SUSTANCIACION", "OFICIO A MIGRACION"), "oficio")
        refs = norma.aplicables({"articulos": ["Art. 333"], "precondiciones": [{"articulo": "Art. 99 num. 3"}]}, "auto")
        self.assertEqual(refs, ["Art. 88", "Art. 89", "Art. 90", "Art. 99", "Art. 333"])

    def test_citas_inexistentes_no_entregadas_y_reformadas(self):
        entregados = norma.textos(IDX, ["Art. 90"])
        doc = "De conformidad con el artículo 90 y el art. 333 del COGEP, y el Art. 999 del mismo cuerpo legal."
        r = verificacion.articulos(doc, [{"articulo": "Art. 90", "motivo": "Contenido."}], entregados, IDX, date(2024, 5, 2))
        por = {f["numero"]: f for f in r["citados"]}
        self.assertTrue(por[90]["valido"])
        self.assertEqual(por[90]["reformas_posteriores"], ["2025-06-26"])
        self.assertFalse(por[333]["entregado"])
        self.assertFalse(por[999]["existe"])
        self.assertAlmostEqual(r["fraccion"], 1 / 3, places=3)

    def test_elementos_exigidos(self):
        auto = ("UNIDAD JUDICIAL CIVIL CUENCA. Cuenca, martes 1 de marzo del 2022.\nVISTOS: En lo principal, la parte actora "
                "PERSONA_1 presentó la demanda. Por cuanto se cumple el art. 333 del COGEP, se dispone convocar a audiencia. "
                "NOTIFÍQUESE.\nPERSONA_2\nJUEZ")
        estados = {e["id"]: e["estado"] for e in verificacion.elementos(auto, "auto")}
        self.assertTrue(all(v == "presente" for v in estados.values()), estados)
        razon = "RAZÓN: siento como tal que el 2 de marzo del 2022 se notificó la providencia.\n[nombre del juez]\nJUEZ"
        estados = {e["id"]: e["estado"] for e in verificacion.elementos(razon, "razon")}
        self.assertEqual(estados["firma"], "faltan_datos")
        self.assertEqual(verificacion.corchetes("Fecha [fecha] y [hora de la audiencia] y [fecha]"),
                         ["[fecha]", "[hora de la audiencia]"])


class ConfianzaTest(unittest.TestCase):
    def test_formula_y_renormalizacion(self):
        sin = confianza.calcular(requisitos=1.0, articulos=0.5, practica=0.2, parecido=None)
        self.assertAlmostEqual(sin["valor"], (0.35 * 1 + 0.25 * 0.5 + 0.15 * 0.2) / 0.75, places=4)
        self.assertAlmostEqual(sin["componentes"]["requisitos"]["peso_efectivo"], 0.35 / 0.75, places=4)
        self.assertFalse(sin["componentes"]["parecido"]["disponible"])
        con = confianza.calcular(requisitos=1.0, articulos=0.5, practica=0.2, parecido=0.8)
        self.assertAlmostEqual(con["valor"], 0.35 + 0.125 + 0.03 + 0.2, places=4)
        self.assertAlmostEqual(sum(c["aporte"] for c in con["componentes"].values()), con["valor"], places=3)
        req = confianza.requisitos([{"cumple": True}, {"cumple": None}], [{"descripcion": "x", "fuente": "Art. 90", "valor": 0.0}])
        self.assertAlmostEqual(req["valor"], 0.5, places=4)


class SaneadorTest(unittest.TestCase):
    def test_lista_blanca(self):
        html = ('<p style="color:red; text-align: justify" onclick="x()">Hola <b>juez</b> &amp; '
                '<a href="javascript:x">enlace</a><img src=x onerror=alert(1)></p><script>alert(1)</script>'
                '<style>p{}</style><span style="background:url(x)">fin</span>')
        out = sanear(html)
        self.assertEqual(out, '<p style="text-align:justify">Hola <b>juez</b> &amp; enlace</p><span>fin</span>')
        self.assertEqual(sanear("<p>sin cerrar <strong>negrita"), "<p>sin cerrar <strong>negrita</strong></p>")


if __name__ == "__main__":
    unittest.main()
