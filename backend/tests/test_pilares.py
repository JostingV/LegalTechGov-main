"""Pruebas de los cuatro pilares del piloto: Zero Trust, Blockchain, Workflow y Open Data.

Usan una base SQLite en memoria (mismas tablas que PostgreSQL) y una red Fabric simulada,
así se ejecutan sin contenedores y cada comprobación se puede leer como un caso de la sustentación.
"""

import unittest
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import create_engine, select, update
from sqlalchemy.pool import StaticPool

from legaltechgov.compartido import db
from legaltechgov.modulos.blockchain.adaptadores.fabric import FabricNoDisponible
from legaltechgov.modulos.blockchain.aplicacion import registro
from legaltechgov.modulos.blockchain.dominio.huella import hoja, huella, nueva_sal
from legaltechgov.modulos.blockchain.dominio.merkle import inclusion_proof, merkle_root, verify_inclusion
from legaltechgov.modulos.zerotrust.dominio.politica import ADMIN, JUEZ, decidir, es_publica, regla_para


class FabricSimulada:
    """Ledger en memoria con la misma regla del contrato: cada lote se escribe una sola vez."""

    def __init__(self):
        self.ledger, self.caida, self.bloque = {}, False, 0

    def registrar_raiz(self, lote_id, raiz, cantidad, cerrado_en):
        if self.caida:
            raise FabricNoDisponible("gateway_no_disponible")
        if lote_id in self.ledger:
            raise FabricNoDisponible("rechazado:batch_already_exists")
        self.bloque += 1
        self.ledger[lote_id] = {"raiz": raiz, "cantidad": cantidad, "tx_id": f"tx{self.bloque}", "bloque": self.bloque}
        return self.ledger[lote_id]

    def consultar_raiz(self, lote_id):
        if self.caida:
            raise FabricNoDisponible("gateway_no_disponible")
        return self.ledger.get(lote_id)


class BaseEnMemoria(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        db.metadata.create_all(engine)
        self.engine = engine

        @contextmanager
        def transaction():
            with engine.begin() as conn:
                yield conn

        @contextmanager
        def read_only():
            with engine.connect() as conn:
                yield conn

        self.patches = [patch.object(registro, "transaction", transaction), patch.object(registro, "read_only", read_only)]
        for p in self.patches:
            p.start()
        self.transaction, self.read_only, self.fabric = transaction, read_only, FabricSimulada()

    def tearDown(self):
        for p in self.patches:
            p.stop()


# ── Zero Trust ────────────────────────────────────────────────────────────
class ZeroTrustTest(unittest.TestCase):
    def test_sin_sesion_no_hay_acceso(self):
        self.assertEqual(decidir(False, "", regla_para("GET", "/api/v1/causas")), (False, 401, "sin_sesion"))

    def test_ruta_no_listada_se_deniega_por_defecto(self):
        self.assertIsNone(regla_para("GET", "/api/ruta-nueva"))
        self.assertEqual(decidir(True, JUEZ, None)[1:], (403, "ruta_sin_politica"))

    def test_el_juez_abre_causas_y_el_administrador_no(self):
        regla = regla_para("GET", "/api/expediente")
        self.assertEqual(regla.causa, "file")                 # además exige que la causa esté asignada
        self.assertTrue(decidir(True, JUEZ, regla)[0])
        self.assertEqual(decidir(True, ADMIN, regla), (False, 403, "rol_no_autorizado"))

    def test_el_administrador_gestiona_y_el_juez_no(self):
        for metodo, ruta in (("GET", "/api/v1/bitacora"), ("POST", "/api/v1/asignaciones"),
                             ("DELETE", "/api/v1/asignaciones"), ("POST", "/api/v1/opendata/publicar"),
                             ("POST", "/api/v1/blockchain/lotes/abc/verificar")):
            regla = regla_para(metodo, ruta)
            self.assertTrue(decidir(True, ADMIN, regla, metodo=metodo)[0], ruta)
            self.assertFalse(decidir(True, JUEZ, regla, metodo=metodo)[0], ruta)

    def test_escritura_desde_otro_origen_se_rechaza(self):
        regla = regla_para("POST", "/api/v1/evaluaciones")
        self.assertEqual(decidir(True, JUEZ, regla, origen_valido=False, metodo="POST")[2], "origen_no_permitido")

    def test_solo_login_salud_y_catalogo_abierto_son_publicos(self):
        self.assertTrue(es_publica("/auth/login") and es_publica("/api/health") and es_publica("/api/public/opendata/catalogo"))
        self.assertFalse(es_publica("/api/v1/causas") or es_publica("/api/healthz"))

    def test_rutas_con_parametros(self):
        self.assertIsNotNone(regla_para("GET", "/api/v1/evaluaciones/1234"))
        self.assertIsNone(regla_para("GET", "/api/v1/evaluaciones/1234/otra"))


class BitacoraTest(unittest.TestCase):
    def test_cambiar_una_entrada_rompe_la_cadena(self):
        from datetime import datetime, timezone

        from legaltechgov.modulos.zerotrust.aplicacion.bitacora import GENESIS, _hash
        a = {"fecha": datetime.now(timezone.utc), "usuario": "juez.demo", "rol": JUEZ, "metodo": "GET", "ruta": "/api/x",
             "causa_ref": "", "decision": "PERMITIDO", "motivo": "", "codigo_http": 200, "hash_anterior": GENESIS}
        a["hash"] = _hash(a)
        b = {**a, "ruta": "/api/y", "hash_anterior": a["hash"]}
        b["hash"] = _hash(b)
        alterada = {**a, "decision": "DENEGADO"}
        self.assertNotEqual(_hash(alterada), a["hash"])     # la entrada alterada ya no coincide con su hash
        self.assertEqual(b["hash_anterior"], a["hash"])


# ── Blockchain ────────────────────────────────────────────────────────────
class HuellaYMerkleTest(unittest.TestCase):
    def test_la_huella_depende_del_contenido_y_de_la_sal(self):
        sal = nueva_sal()
        self.assertEqual(huella({"a": 1, "b": 2}, sal), huella({"b": 2, "a": 1}, sal))   # JSON canónico
        self.assertNotEqual(huella({"a": 1}, sal), huella({"a": 2}, sal))
        self.assertNotEqual(huella({"a": 1}, sal), huella({"a": 1}, nueva_sal()))
        with self.assertRaises(ValueError):
            huella({"a": 1}, "00" * 16)                                                   # S7: sal de 32 bytes

    def test_prueba_merkle(self):
        hojas = [hoja({"n": i}, nueva_sal()) for i in range(5)]
        raiz = merkle_root(hojas)
        for i in range(5):
            self.assertTrue(verify_inclusion(hojas[i], i, 5, inclusion_proof(i, hojas), raiz))
        self.assertFalse(verify_inclusion(hoja({"n": 9}, nueva_sal()), 2, 5, inclusion_proof(2, hojas), raiz))


class RegistroTest(BaseEnMemoria):
    def _registrar(self, n=3):
        with self.transaction() as conn:
            return [registro.registrar(conn, "evaluacion", {"n": i, "resultado": "CUMPLE"}, "c-1") for i in range(n)]

    def test_ciclo_completo_registro_lote_anclaje_verificacion(self):
        ids = self._registrar()
        resultado = registro.ciclo(self.fabric)
        self.assertEqual(resultado["anclaje"][0]["estado"], "ANCLADO")
        self.assertEqual(len(self.fabric.ledger), 1)                        # en Fabric solo viaja la raíz
        with self.read_only() as conn:
            v = registro.verificar(conn, ids[1], self.fabric)
            p = registro.prueba(conn, ids[1])
        self.assertEqual(v["estado"], "VERIFICADO")
        self.assertEqual(set(v["checks"]), {"contenido_intacto", "incluido_en_lote", "raiz_igual_a_fabric"})
        self.assertNotIn("contenido", p)                                    # la prueba no expone el contenido
        self.assertNotIn("sal", p)

    def test_alterar_la_base_se_detecta(self):
        ids = self._registrar()
        registro.ciclo(self.fabric)
        with self.transaction() as conn:
            conn.execute(update(db.registros).where(db.registros.c.id == ids[0])
                         .values(contenido={"n": 0, "resultado": "INCUMPLE"}))
        with self.read_only() as conn:
            v = registro.verificar(conn, ids[0], self.fabric)
            lote = registro.verificar_lote(conn, conn.execute(select(db.lotes.c.id)).scalar(), self.fabric)
        self.assertEqual((v["estado"], v["checks"]["contenido_intacto"]), ("ALTERADO", False))
        self.assertEqual((lote["estado"], lote["registros_alterados"]), ("ALTERADO", [ids[0]]))

    def test_rehacer_huella_y_raiz_en_la_base_tambien_se_detecta(self):
        """Aunque el atacante recalcule todo en PostgreSQL, la raíz de Fabric no cambia."""
        ids = self._registrar()
        registro.ciclo(self.fabric)
        with self.transaction() as conn:
            r = conn.execute(select(db.registros).where(db.registros.c.id == ids[0])).mappings().first()
            nuevo = {"n": 0, "resultado": "INCUMPLE"}
            conn.execute(update(db.registros).where(db.registros.c.id == ids[0]).values(
                contenido=nuevo, huella=huella(nuevo, r["sal"]).hex(), hoja=hoja(nuevo, r["sal"]).hex()))
            hojas = [bytes.fromhex(h) for (h,) in conn.execute(select(db.registros.c.hoja).order_by(db.registros.c.posicion))]
            conn.execute(update(db.lotes).values(raiz=merkle_root(hojas).hex()))
        with self.read_only() as conn:
            v = registro.verificar(conn, ids[0], self.fabric)
        self.assertEqual(v["estado"], "ALTERADO")
        self.assertFalse(v["checks"]["raiz_igual_a_fabric"])

    def test_si_fabric_no_responde_el_lote_espera_y_luego_se_ancla(self):
        ids = self._registrar(2)
        self.fabric.caida = True
        self.assertEqual(registro.ciclo(self.fabric)["anclaje"][0]["estado"], "PENDIENTE")
        with self.read_only() as conn:
            self.assertEqual(registro.verificar(conn, ids[0], self.fabric)["estado"], "PENDIENTE_DE_ANCLAJE")
        self.fabric.caida = False
        self.assertEqual(registro.ciclo(self.fabric)["anclaje"][0]["estado"], "ANCLADO")
        with self.read_only() as conn:
            self.assertTrue(registro.verificar(conn, ids[0], self.fabric)["valido"])

    def test_recupera_un_anclaje_cuya_respuesta_se_perdio(self):
        self._registrar(1)
        with self.transaction() as conn:
            lote_id = registro.cerrar_lote(conn)
        with self.read_only() as conn:
            lote = conn.execute(select(db.lotes)).mappings().first()
        self.fabric.registrar_raiz(lote_id, lote["raiz"], lote["cantidad"], "2026-01-01T00:00:00Z")   # escrito, sin recibo
        self.assertEqual(registro.anclar_pendientes(self.fabric)[0]["estado"], "ANCLADO")


# ── Workflow y Open Data ─────────────────────────────────────────────────
class WorkflowYOpenDataTest(BaseEnMemoria):
    def setUp(self):
        super().setUp()
        from legaltechgov.modulos.workflow.aplicacion import servicio as workflow
        self.workflow = workflow
        with self.transaction() as conn:
            for i in range(4):
                conn.execute(db.causas.insert().values(ref=f"c-{i}", numero=f"N{i}", archivo=f"N{i}.json", proceso="141",
                                                       materia="", tipo_accion="", actuaciones=1))
                reglas = [{"regla": "R1", "nombre": "Contestación", "articulo": "Art. 333", "estado": "CUMPLE"},
                          {"regla": "R2", "nombre": "Sentencia", "articulo": "Art. 93",
                           "estado": "INCUMPLE" if i == 0 else "CUMPLE"}]
                conn.execute(db.evaluaciones.insert().values(
                    id=f"e-{i}", causa_ref=f"c-{i}", proceso="141", estado="NEEDS_REVIEW", evaluado_por="juez.demo",
                    resultado={"rule_results": reglas}, hash_resultado="h", registro_id="r", revision="PENDIENTE"))

    def test_el_juez_decide_y_su_decision_queda_registrada(self):
        with self.transaction() as conn:
            out = self.workflow.revisar(conn, evaluation_id="e-0", usuario="juez.demo", decision="CONFIRMED", comentario="")
            reg = conn.execute(select(db.registros).where(db.registros.c.tipo == "revision")).mappings().first()
        self.assertEqual((out["review_status"], out["status"]), ("CONFIRMED", "COMPLETED"))
        self.assertEqual(reg["contenido"]["decision"], "CONFIRMED")

    def test_corregir_o_rechazar_exige_justificacion_y_no_se_revisa_dos_veces(self):
        from legaltechgov.compartido.errores import PilotError
        with self.transaction() as conn:
            with self.assertRaises(PilotError):
                self.workflow.revisar(conn, evaluation_id="e-1", usuario="juez.demo", decision="REJECTED", comentario=" ")
            self.workflow.revisar(conn, evaluation_id="e-1", usuario="juez.demo", decision="CORRECTED", comentario="Fecha mal leída")
            with self.assertRaises(PilotError):
                self.workflow.revisar(conn, evaluation_id="e-1", usuario="juez.demo", decision="CONFIRMED", comentario="")

    def test_open_data_solo_publica_grupos_grandes_y_revisados(self):
        from legaltechgov.modulos.opendata import aplicacion as opendata
        with self.transaction() as conn:
            for i in range(3):
                self.workflow.revisar(conn, evaluation_id=f"e-{i}", usuario="juez.demo", decision="CONFIRMED", comentario="")
            datos = opendata.construir(conn)
        filas = {(f["regla"], f["resultado"]): f["causas"] for f in datos["filas"]}
        self.assertEqual(datos["causas_revisadas"], 3)                    # e-3 no se revisó: no entra
        self.assertEqual(filas, {("Contestación", "CUMPLE"): 3})          # grupos de 1 y 2 causas se omiten
        self.assertEqual(datos["grupos_omitidos"], 2)
        texto = str(datos)
        self.assertNotIn("c-0", texto)                                    # sin referencias a causas
        self.assertNotIn("juez.demo", texto)

    def test_publicar_y_verificar_dataset(self):
        from legaltechgov.modulos.opendata import aplicacion as opendata
        with self.transaction() as conn:
            for i in range(3):
                self.workflow.revisar(conn, evaluation_id=f"e-{i}", usuario="juez.demo", decision="CONFIRMED", comentario="")
            d = opendata.publicar(conn, "admin.demo")
        registro.ciclo(self.fabric)
        with self.read_only() as conn:
            self.assertEqual(opendata.verificar(conn, d["id"], self.fabric)["estado"], "VERIFICADO")
            csv, _ = opendata.archivo(conn, d["id"], "csv")
        self.assertTrue(csv.decode().startswith("proceso,regla,articulo,resultado,causas"))
        with self.transaction() as conn:
            fila = conn.execute(select(db.datasets.c.filas)).scalar()
            fila["filas"][0]["causas"] = 30
            conn.execute(update(db.datasets).values(filas=fila))
        with self.read_only() as conn:
            self.assertEqual(opendata.verificar(conn, d["id"], self.fabric)["estado"], "ALTERADO")


if __name__ == "__main__":
    unittest.main()
