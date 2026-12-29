"""Seudonimización de datos personales antes de enviar texto de una causa al modelo, y restauración en pantalla.

Tres capas, en este orden sobre cada texto:
  1. Identificadores con formato: correos, números de juicio, teléfonos y cuentas (por su contexto),
     casilleros, matrículas y placas, cédulas y RUC (con dígito verificador) y cualquier otra cifra de
     7 o más dígitos que no sea fecha ni monto; direcciones por sus disparadores («domiciliado en»,
     «calles», «Av.», «manzana»…).
  2. Nombres por contexto: tras un título (Abg., Dr., señora…), un rol procesal (demandado, actor,
     «propuesta por», «en contra de», «a favor de»…) o en la línea de firma («… - JUEZA»).
  3. Propagación: cada persona hallada se busca en todos los textos por sus palabras, en cualquier
     orden y en mayúsculas o no, tolerando una letra distinta en palabras de 5 o más letras
     («Leonidad» ↔ «LEONIDAS»). Un apellido suelto solo se reemplaza tras un título («el señor Vaca»).

Cada dato se reemplaza por un seudónimo estable dentro de la causa (PERSONA_1, CEDULA_1…), que la
respuesta del modelo conserva y la pantalla restaura. En los ejemplos de estilo tomados de OTRAS causas
(``generico=True``) no hay restauración: los nombres quedan «N.N.» y las cifras en ceros.

Lo que no se detecta con certeza queda en ``dudosas`` (secuencias de dos a seis palabras con mayúscula
inicial que no son nombres conocidos ni frases institucionales) para revisarlo antes de la primera
llamada real; ``residuos`` lista palabras de personas conocidas que quedaron sin reemplazar.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .dates import fold

TIPOS = ("PERSONA", "CEDULA", "RUC", "CORREO", "TELEFONO", "CUENTA", "DIRECCION", "IDENTIFICADOR", "JUICIO")
TOKEN_RE = re.compile(r"\b(?:" + "|".join(TIPOS) + r")_\d+\b")
GENERICOS = {"PERSONA": "N.N.", "CEDULA": "0000000000", "RUC": "0000000000001", "CORREO": "correo@dominio",
             "TELEFONO": "0000000", "CUENTA": "000000", "DIRECCION": "[dirección]", "IDENTIFICADOR": "000",
             "JUICIO": "00000-0000-00000"}

_MAY = "A-ZÁÉÍÓÚÑÜ"
_MIN = "a-záéíóúñü"
TOK = rf"(?:[{_MAY}][{_MIN}]+(?:-[{_MAY}][{_MIN}]+)?|[{_MAY}]{{2,}}(?:-[{_MAY}]{{2,}})?)"
TOK_RE = re.compile(TOK)
PART = r"(?:de|del|DE|DEL|De|Del)(?:\s+(?:la|las|los|LA|LAS|LOS|La|Las|Los))?"
NOMBRE = rf"{TOK}(?:[^\S\n]+(?:{PART}[^\S\n]+)?{TOK}){{0,6}}"                 # tras un disparador: hasta 7 palabras
CORRIDA_RE = re.compile(rf"(?<![{_MIN}{_MAY}\w]){TOK}(?:\s+(?:{PART}\s+)?{TOK})*")   # secuencia con mayúscula, sin límite

TITULOS = (r"señor(?:a|ita|es|as)?|sr\.|sra\.|srta\.|don|doña|abg\.?|ab\.|abogad[oa]s?|dr\.|dra\.|doctor(?:a|es)?|lcd[oa]\.?|lic\.|"
           r"licenciad[oa]|ing\.|ingenier[oa]|eco\.|econ\.|economista|tlgo\.|tecn[oó]log[oa]|arq\.|msc\.|mgs\.|mgtr\.|phd\.")
TITULO_FIN_RE = re.compile(rf"(?i:(?<![\w])(?:{TITULOS}))\s*(?:\(a\)\s*)?$")
ROLES = (r"(?:propuest|presentad|seguid|deducid|interpuest|plantead|promovid|suscrit|firmad|patrocinad|representad)[oa]s?\s+por"
         r"|sigue[n]?|en\s+contra\s+de|contra|(?:a|en)\s+favor\s+de|[;,]\s*y\s*,|a\s+nombre\s+de|conferid[oa]\s+a|comparece[n]?|"
         r"(?:actor|actora|actores|accionante|accionantes|demandante|demandantes|demandad[oa]s?|accionad[oa]s?|"
         r"ejecutad[oa]s?|ejecutante|requirente|compareciente|c[oó]nyuge|perito|citador[a]?|"
         r"secretari[oa](?:\s+(?:titular|encargad[oa]|subrogante|ad-hoc))?|juez[a]?|jueza|nombre|procurador(?:a)?(?:\s+judicial)?|"
         r"arrendador[a]?|arrendatari[oa]|inquilin[oa]|propietari[oa]|deudor[a]?|acreedor[a]?|garante|herederos?)"
         r"(?:\s*\((?:es|a|s|as)\))?")
_ART = r"(?:\s+(?:el|la|los|las|al|del))?"
_TIT = rf"(?:{TITULOS})(?:(?<=\.)|\b)\.?,?"            # el título termina en punto o en límite de palabra («don» ≠ «donde»)
# El disparador no distingue mayúsculas; el nombre sí (palabras con mayúscula inicial o en mayúsculas).
# Grupo «t»: hubo título (Abg., Dr., señora…); sin él, un rol solo no basta para tomar una palabra suelta.
DISPARADOR_RE = re.compile(
    rf"(?i:(?:\b|(?<=[;,]))(?:{ROLES})(?![\w]){_ART}\s*[:,]?\s*(?P<t1>(?:{_TIT}\s*)*)|(?<![\w])(?P<t2>{_TIT})\s*(?:\(a\)\s*)?(?:{_TIT}\s*)*)"
    # una inicial suelta antes del nombre se tolera, salvo las letras que son palabras («A», «E», «O», «U», «Y»)
    rf"(?:\b[B-DF-NP-TV-XZÑ]\b[^\S\n]+)?(?P<n>{NOMBRE})(?P<y>[^\S\n]+[yY][^\S\n]+(?:a[^\S\n]+)?(?:{_TIT}[^\S\n]*)?{NOMBRE})?")
FIRMA_RE = re.compile(
    rf"(?m)^[ \t]*(?:F\)\s*)?(?i:(?:(?:{TITULOS})\s*)*)(?P<n>[{_MAY}]{{2,}}(?:[ \t]+(?:DE[ \t]+(?:LA[ \t]+|LOS[ \t]+)?|DEL[ \t]+)?[{_MAY}]{{2,}}){{1,6}})"
    r"[ \t]*(?:\n|[-–,])[ \t]*(?i:JUEZ|JUEZA|SECRETARI[OA]|CITADOR|ACTUARI[OA])")

# Palabras que no forman parte de un nombre de persona: instituciones, cargos, actos, lugares y palabras
# comunes del español que aparecen en mayúsculas en razones y actas.
NO_NOMBRE = set("""
unidad judicial civil juzgado tribunal corte provincial nacional justicia republica ecuador codigo organico general
procesos cogep juez jueza secretario secretaria notifiquese cumplase notifiquese actuario actuaria titular despacho
auto autos sentencia razon razones oficio oficios acta actas sumario juicio proceso causa demanda articulo articulos
art arts banco produbanco pichincha ministerio ley leyes fiscalia consejo judicatura direccion registro propiedad
municipio municipal gad sociedad compania cia ltda anonima cooperativa canton provincia parroquia ciudad familia mujer
ninez adolescencia multicompetente inquilinato penal laboral trabajo constitucion constitucional vistos atento
agreguese agregase incorporese tengase hagase providencia sustanciacion interlocutorio audiencia unica citacion
notificacion ejecucion ejecutoria mandamiento conciliacion resolucion calificacion contestacion inadmision archivo
abandono certifico siento senor senora senores senoras dr dra abg ab lcdo lcda ing doctor doctora abogado abogada
licenciado licenciada sr sra perito citador primero tercero cuarto quinto sexto septimo octavo noveno decimo
unico considerando antecedentes lunes martes miercoles jueves viernes sabado domingo enero febrero marzo abril mayo
junio julio agosto septiembre octubre noviembre diciembre dolares estados unidos america norte sur centro oficina sala
ventanilla sorteo casilla casillero correo electronico telefono cedula ciudadania identidad pasaporte ruc emitido
emitida firma electronica digital certificado documento documentos anexo anexos foja fojas copia copias original
policia migracion sri iess biess cnt cnel agencia superintendencia defensoria publica defensor procuraduria
contraloria presidencia asamblea sistema satje esigef expediente legal debida forma presente atentamente dios patria
libertad administrando nombre pueblo soberano autoridad edificio piso bloque nro numero nombres apellidos parte partes
actor actora actores demandado demandada demandados demandadas accionante accionado accionada requirente
que quien quienes cual cuales en el la los las lo por para con sin se su sus al a o u e y ni no si es son fue fueron
ha han he hay sido ser esta este esto estos estas ese esa eso esos esas aquel dicho dicha dichos dichas mismo misma
otro otra otros otras todo toda todos todas cada uno una unos unas como pero mas ya tan muy sobre ante bajo desde hasta
entre hacia mediante durante segun conforme dentro fuera tras cuando donde mientras porque pues asi tambien
comparece comparecen presenta presentan solicita solicitan manifiesta indica expone dispone ordena resuelve
dispongo ordeno resuelvo declara declarase acepta rechaza niega concede tiene tienen hace hacen sea sean
dias dia mes meses ano anos hora horas minutos fecha fechas plazo termino terminos tiempo vez veces
fines efectos lugar caso casos manera forma modo calidad cargo virtud merito base atencion cuenta cumplimiento
debe deben puede pueden podra deberan sera seran haber habiendo siendo estando teniendo
contra siguiente siguientes anterior anteriores principal secundaria referencia croquis
abogados abogadas doctores responsable responsables recibi recibido recibida recibe conforme posible imposible
excepcion excepciones previa previas prueba pruebas documental testimonial pericial practicado practicada
pago pagos pension pensiones locativa locativas canon canones arrendamiento contrato contratos acuerdo acuerdos
conciliatorio conciliatorios cumplido cumplida cumplir encuentra aprueba apruebo admite admitida inadmite
arrendador arrendadora arrendatario arrendataria inquilino inquilina propietario propietaria deudor deudora
acreedor acreedora garante heredero herederos conyuge procurador procuradora ejecutado ejecutada ejecutante
compareciente citado citada ciudadano ciudadana mayor menor edad ecuatoriano ecuatoriana domicilio sede materia
un total persona personas identificador
""".split())

# Nombres de pila frecuentes en el Ecuador (sin tildes): una secuencia con mayúsculas que lleva uno es una
# persona aunque no la anteceda título ni rol («cuyo nombre es Emilia Lizbeth Cevallos Valverde»). Se excluyen
# los que también son palabras comunes (paz, luz, cruz, victoria, gloria…) y «segundo», que es ordinal.
NOMBRES_PILA = set("""
abel abigail adolfo adrian adriana agustin aida alba alberto alejandra alejandro alex alexandra alexis alfonso
alfredo alicia alison allison alma alonso alvaro amanda amelia ana anabel andrea andres angel angela angelica
angie anibel antonella antonia antonio ariana ariel armando arturo augusto aurelio aurora bayron beatriz belen
benjamin bernardo betty blanca braulio brenda bryan byron camila camilo carla carlos carmen carolina catalina
cecilia cesar christian cinthya cintia clara claudia claudio cristian cristina cristobal cynthia daniel daniela
danny dario david dayana debora delia denis denise diana diego dolores domenica edgar edison eduardo edwin elena
elias elizabeth elsa elvia emilia emilio emily enrique ernesto esteban estefania estela eugenia eulalia eva
evelyn fabian fabiola fanny fatima federico felipe felix fernanda fernando fidel flor franklin francisco
freddy fredy gabriel gabriela galo genaro geovanny gerardo german gilberto gina giovanni gisela glenda gonzalo
graciela gregorio guadalupe guillermo gustavo hector helen hernan hernando hilda homero hugo ignacio ines irene
iris isaac isabel ismael israel ivan ivonne jacqueline jaime janeth javier jazmin jefferson jennifer jenny
jessica jesus jhon jimena joel johanna jonathan jorge jose josefina joselyn juan juana julia julian juliana
julio karen karina karla katherine kevin leonardo leonidas leonor leticia lidia liliana lizbeth lorena lorenzo
lourdes lucia luciana lucy luis luisa mabel magdalena manuel manuela marcela marcelo marco marcos margarita
maria mariana mariano maribel maricela marina mario maritza marlene marlon martha martin mateo matias mauricio
mayra melissa mercedes miguel milton miriam monica nancy natalia nelly nelson nicolas oscar olga omar
pablo pamela patricia patricio paola paula paulina pedro rafael ramiro ramon raquel raul rebeca regina renato
ricardo roberto rocio rodrigo rolando romulo rosa rosario ruben ruth sandra santiago sara sebastian sergio
silvana silvia simon sofia sonia stalin susana tamara tania teresa tomas ulises valentina valeria vanessa
veronica vicente victor vilma violeta viviana walter washington wilmer wilson ximena xavier yadira yolanda
abraham alcides anibal betsy carlota clemente cornelio efrain eloy elvis emma enma ezequiel fausto gladys hilario
holger hortensia humberto jacinto janneth jeaneth jhoana jhonny johana johnny joffre katty kleber lenin lilia
medardo melba mercy nestor nidia nube orlando oswaldo pascual piedad rene rigoberto rosendo silvio teodoro tito
vinicio wilfrido william xiomara yesenia yessenia zoila
""".split())
PARTICULAS = {"de", "del", "la", "las", "los", "y"}

# Ciudades y provincias del Ecuador: nunca se toman como nombre de persona.
LUGARES = set("""
cuenca azogues guaranda tulcan riobamba latacunga machala esmeraldas guayaquil ibarra loja babahoyo portoviejo
macas tena puyo quito ambato zamora orellana sucumbios galapagos milagro duran samborondon daule manta quevedo
pasaje chone otavalo cayambe sangolqui ruminahui morona napo pastaza bolivar carchi chimborazo cotopaxi imbabura
manabi tungurahua guayas azuay canar tsachilas paute gualaceo sigsig giron chordeleg nabon pucara
""".split())
_VACIAS = NO_NOMBRE      # cortan un nombre; los lugares no (Bolívar, Loja o Calle también son apellidos)

DIRECCION_RE = re.compile(
    r"(?P<pre>\b(?:domiciliad[oa]s?\s+en|domicilio\s+(?:ubicado\s+)?(?:en|es)?|direcci[oó]n\s+(?:domiciliaria\s+)?(?:es|en)?|"
    r"reside[n]?\s+en|residente[s]?\s+en|ubicad[oa]s?\s+en|situad[oa]s?\s+en|con\s+domicilio\s+en|"
    r"vive[n]?\s+en|ubicaci[oó]n)\s*[:,]?\s*(?:(?:el|la|las|los)\s+)?)"
    r"(?P<d>(?:calles?|av\.?|avenida|barrio|ciudadela|cdla\.?|urbanizaci[oó]n|urb\.?|sector|manzana|mz\.?|"
    r"villa|solar|lote|conjunto|km\.?|kil[oó]metro|v[ií]a|pasaje|psje\.?|edificio|recinto|comunidad)\b[^.;\n]{3,160})", re.I)
# Fuera de un disparador, «calle» solo en minúsculas («Calle» y «CALLE» son también apellido); el plural, las
# demás palabras de dirección y las abreviaturas con punto, en cualquier forma.
CALLE_RE = re.compile(r"(?P<d>(?:\bcalle\b|(?i:\b(?:calles|avenida|ciudadela|urbanizaci[oó]n|manzana)\b)|(?i:\b(?:av|cdla|mz|urb)\.))"
                      r"\s+[^.;\n]{3,120})")
CORREO_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
JUICIO_RE = re.compile(r"(?<![\w-])(?:\d{5}|\d{2}[A-Z]\d{2})-?\d{4}-?\d{5}[A-Z]?(?![\w-])")
TELEFONO_RE = re.compile(r"(?P<pre>\b(?:tel[eé]fonos?|telfs?\.?|tlfs?\.?|celular(?:es)?|cel\.?|m[oó]vil|convencional|whatsapp)"
                         r"\s*(?:No\.?|N[°º]\.?|nro\.?|n[uú]mero)?\s*[:.]?\s*)(?P<v>\+?\(?\d[\d \-()]{5,18}\d)", re.I)
CUENTA_RE = re.compile(r"(?P<pre>\b(?:cuenta|cta\.?)\s+(?:de\s+ahorros?|corriente|bancaria)?\s*(?:No\.?|N[°º]\.?|nro\.?|n[uú]mero)?"
                       r"\s*[:.]?\s*)(?P<v>\d[\d\-]{4,22}\d)", re.I)
CASILLA_RE = re.compile(r"(?P<pre>\b(?:casill(?:a|ero)s?(?:\s+(?:judicial(?:es)?|electr[oó]nic[oa]s?))?|matr[ií]cula(?:\s+profesional)?|"
                        r"mat\.|foro(?:\s+de\s+abogados)?|registro\s+profesional|placas?)"
                        r"\s*(?:No\.?|N[°º]\.?|nro\.?|n[uú]mero)?\s*[:.]?\s*)(?P<v>[A-Z]{0,3}-?\d[\w\-.]{0,18}\d|\d)", re.I)
NUMERO_RE = re.compile(r"(?<![\w.,/-])(?P<v>\d[\d\-]{5,}\d)(?![\w/]|[.,]\d|-\d)")
FECHA_NUM_RE = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{4}")
CEDULA_CONTEXTO = re.compile(r"(?:c[eé]dula|c\.\s?i\.|ciudadan[ií]a|identidad|identificaci[oó]n|pasaporte)[^\d]{0,30}$", re.I)
MONTO_CONTEXTO = re.compile(r"(?:\$|usd|us\$|d[oó]lares)\s*$", re.I)
MAX_PALABRAS_NOMBRE = 8


def cedula_valida(digitos: str) -> bool:
    """Dígito verificador de la cédula ecuatoriana (módulo 10)."""
    if len(digitos) != 10 or not digitos.isdigit():
        return False
    prov, tercero = int(digitos[:2]), int(digitos[2])
    if not (1 <= prov <= 24 or prov == 30) or tercero >= 6:
        return False
    total = 0
    for i, ch in enumerate(digitos[:9]):
        v = int(ch) * (2 if i % 2 == 0 else 1)
        total += v - 9 if v > 9 else v
    return (10 - total % 10) % 10 == int(digitos[9])


def _palabras(nombre: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", fold(nombre)) if w not in PARTICULAS]


def _partes(palabra_plegada: str) -> list[str]:
    """«sm-san» → [«sm», «san»]: las palabras con guion se comparan por partes, como se registran."""
    return [x for x in re.findall(r"[a-z]+", palabra_plegada)] or [palabra_plegada]


def una_letra(a: str, b: str) -> bool:
    """Distancia de edición ≤ 1 (solo en palabras de 5 o más letras; las cortas deben ser iguales)."""
    if a == b:
        return True
    if min(len(a), len(b)) < 5 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    if len(a) > len(b):
        a, b = b, a
    i = j = diff = 0
    while i < len(a) and j < len(b):
        if a[i] != b[j]:
            diff += 1
            j += 1
            if diff > 1:
                return False
        else:
            i += 1
            j += 1
    return True


def _contenida(palabras, conjunto) -> bool:
    return all(any(una_letra(w, x) for x in conjunto) for w in palabras)


@dataclass
class _Persona:
    token: str
    palabras: set[str]
    forma: str


@dataclass
class Seudonimos:
    """Seudónimos estables de una causa. ``generico``: sin restauración (ejemplos de otras causas)."""
    generico: bool = False
    originales: dict[str, str] = field(default_factory=dict)       # seudónimo → dato original (para restaurar)
    _por_valor: dict[tuple[str, str], str] = field(default_factory=dict)
    _personas: list[_Persona] = field(default_factory=list)
    _cuenta: Counter = field(default_factory=Counter)
    dudosas: Counter = field(default_factory=Counter)

    # ── registro ──────────────────────────────────────────────────────────────
    def _token(self, tipo: str, valor: str, clave: str | None = None) -> str:
        clave = clave if clave is not None else re.sub(r"\W", "", fold(valor))
        key = (tipo, clave)
        if key not in self._por_valor:
            self._cuenta[tipo] += 1
            tok = f"{tipo}_{self._cuenta[tipo]}"
            self._por_valor[key] = tok
            self.originales[tok] = valor.strip()
        return self._por_valor[key]

    def _salida(self, tok: str) -> str:
        return GENERICOS[tok.split("_")[0]] if self.generico else tok

    def persona(self, nombre: str) -> str | None:
        """Registra (o reconoce) una persona y devuelve su seudónimo."""
        palabras = [w for w in _palabras(nombre) if w not in _VACIAS]
        if not palabras or (len(palabras) == 1 and len(palabras[0]) < 4) or all(w in LUGARES for w in palabras):
            return None
        conj = set(palabras)
        if len(conj) == 1:
            # Un apellido suelto («Abg. Pérez») es la persona ya conocida que lo lleva, si hay una sola.
            duenos = [p for p in self._personas if _contenida(conj, p.palabras)]
            if len(duenos) == 1:
                return duenos[0].token
        for p in self._personas:
            corto, largo = (conj, p.palabras) if len(conj) <= len(p.palabras) else (p.palabras, conj)
            if len(corto) >= 2 and _contenida(corto, largo) or (len(corto) == len(largo) == 1 and _contenida(corto, largo)):
                if len(conj) > len(p.palabras):           # la forma más completa queda como original
                    p.palabras |= conj
                    p.forma = nombre.strip()
                    self.originales[p.token] = p.forma
                return p.token
        self._cuenta["PERSONA"] += 1
        tok = f"PERSONA_{self._cuenta['PERSONA']}"
        self._personas.append(_Persona(tok, conj, nombre.strip()))
        self.originales[tok] = nombre.strip()
        return tok

    # ── detección ─────────────────────────────────────────────────────────────
    def aprender(self, textos) -> None:
        """Primera pasada: registra las personas de todos los textos para propagarlas después."""
        for texto in textos:
            for nombre in self.nombres_en(texto or ""):
                self.persona(nombre)

    @staticmethod
    def _recortar(nombre: str) -> str:
        words = nombre.split()
        while words and fold(words[0]).strip(".,") in _VACIAS | PARTICULAS:
            words.pop(0)
        for i, w in enumerate(words):            # un nombre no cruza una palabra institucional o común
            if fold(w).strip(".,") in _VACIAS:
                words = words[:i]
                break
        while words and fold(words[-1]).strip(".,") in PARTICULAS:
            words.pop()
        return " ".join(words)

    def nombres_en(self, texto: str) -> list[str]:
        texto = unicodedata.normalize("NFC", texto or "")
        out = []
        for m in DISPARADOR_RE.finditer(texto):
            titulo = bool((m["t1"] or "").strip() or m["t2"])
            for parte in (m["n"], re.sub(rf"^[^\S\n]+[yY][^\S\n]+(?:a[^\S\n]+)?(?i:{_TIT}[^\S\n]*)?", "", m["y"] or "")):
                primera = fold((parte or "").split()[0]).strip(".,") if (parte or "").split() else ""
                if primera in _VACIAS:
                    continue                     # el nombre empieza justo tras el disparador: «DEMANDADA NO ES POSIBLE…» no
                nombre = self._recortar(parte or "")
                # tras un rol sin título hacen falta dos palabras: «la parte actora ACLARE» no es un nombre
                if nombre and (titulo or len(_palabras(nombre)) >= 2):
                    out.append(nombre)
        for m in FIRMA_RE.finditer(texto):
            nombre = self._recortar(m["n"])
            if nombre:
                out.append(nombre)
        out.extend(self._con_nombre_de_pila(texto))
        return out

    @staticmethod
    def _con_nombre_de_pila(texto: str) -> list[str]:
        """Secuencias con mayúscula, sin disparador, que llevan un nombre de pila frecuente: de tres a seis
        palabras con al menos uno («Vaca Mejía Miriam Janeth»), o dos que empiezan por él («Jennifer Muñoz»)."""
        out = []
        for m in CORRIDA_RE.finditer(texto):
            grupo: list[re.Match] = []
            for w in list(TOK_RE.finditer(m.group(0))) + [None]:
                f = fold(w.group(0)) if w else ""
                if w and f not in _VACIAS:
                    grupo.append(w)                      # «DE LA» dentro de un nombre se conserva
                    continue
                while grupo and fold(grupo[-1].group(0)) in PARTICULAS:
                    grupo.pop()
                while grupo and fold(grupo[0].group(0)) in PARTICULAS:
                    grupo.pop(0)
                utiles = [fold(x.group(0)) for x in grupo if fold(x.group(0)) not in PARTICULAS]
                partes = [p for u in utiles for p in u.split("-")]
                es_nombre = (3 <= len(utiles) <= 6 and any(p in NOMBRES_PILA for p in partes)) or (
                    len(utiles) == 2 and utiles[0] in NOMBRES_PILA and utiles[1] not in NOMBRES_PILA
                    and utiles[1] not in LUGARES)
                if es_nombre and not all(u in LUGARES for u in utiles):
                    out.append(m.group(0)[grupo[0].start():grupo[-1].end()])
                grupo = []
        return out

    # ── aplicación ────────────────────────────────────────────────────────────
    def aplicar(self, texto: str) -> str:
        """Reemplaza los datos personales del texto por sus seudónimos."""
        if not texto:
            return texto or ""
        texto = unicodedata.normalize("NFC", texto)
        texto = CORREO_RE.sub(lambda m: self._salida(self._token("CORREO", m.group(0))), texto)
        texto = JUICIO_RE.sub(lambda m: self._salida(self._token("JUICIO", m.group(0), clave=re.sub(r"\W", "", m.group(0)))), texto)
        texto = TELEFONO_RE.sub(lambda m: m["pre"] + self._salida(self._token("TELEFONO", m["v"], clave=re.sub(r"\D", "", m["v"]))), texto)
        texto = CUENTA_RE.sub(lambda m: m["pre"] + self._salida(self._token("CUENTA", m["v"], clave=re.sub(r"\D", "", m["v"]))), texto)
        texto = CASILLA_RE.sub(lambda m: m["pre"] + self._salida(self._token("IDENTIFICADOR", m["v"])), texto)
        texto = NUMERO_RE.sub(lambda m: self._numero(m), texto)
        texto = DIRECCION_RE.sub(lambda m: m["pre"] + self._salida(self._token("DIRECCION", m["d"])), texto)
        texto = CALLE_RE.sub(lambda m: self._salida(self._token("DIRECCION", m["d"])), texto)
        for nombre in self.nombres_en(texto):
            self.persona(nombre)
        return self._personas_en(texto)

    def _numero(self, m: re.Match) -> str:
        v, texto = m["v"], m.string
        digitos = re.sub(r"\D", "", v)
        antes = texto[max(0, m.start() - 40):m.start()]
        if len(digitos) < 7 or FECHA_NUM_RE.fullmatch(v) or MONTO_CONTEXTO.search(antes) \
                or re.match(r"\s*(?:d[oó]lares|usd)\b", texto[m.end():m.end() + 10], re.I):
            return v
        if len(digitos) == 13 and digitos.endswith("001"):
            tipo = "RUC"
        elif CEDULA_CONTEXTO.search(antes) or (len(digitos) == 10 and cedula_valida(digitos)):
            tipo = "CEDULA"
        elif len(digitos) in (9, 10) and re.match(r"0[2-79]", digitos):
            tipo = "TELEFONO"
        else:
            tipo = "IDENTIFICADOR"
        return self._salida(self._token(tipo, v, clave=digitos))

    def _personas_en(self, texto: str) -> str:
        reemplazos: list[tuple[int, int, str]] = []
        conocidas = {w for p in self._personas for w in p.palabras}
        for m in CORRIDA_RE.finditer(texto):
            words = [(fold(w.group(0)), m.start() + w.start(), m.start() + w.end()) for w in TOK_RE.finditer(m.group(0))]
            ok = [w in PARTICULAS or (w not in _VACIAS and all(any(una_letra(p, x) for x in conocidas) for p in _partes(w)))
                  for w, _, _ in words]
            self._tramos(words, ok, 0, len(words), texto, reemplazos)
        out, last = [], 0
        for a, b, tok in sorted(reemplazos):
            out.append(texto[last:a])
            out.append(self._salida(tok))
            last = b
        out.append(texto[last:])
        return "".join(out)

    def _tramos(self, words, ok, lo, hi, texto, reemplazos) -> None:
        """Reemplaza en words[lo:hi] el tramo más largo que sea una persona conocida; sigue a ambos lados."""
        if lo >= hi:
            return
        for size in range(min(MAX_PALABRAS_NOMBRE, hi - lo), 0, -1):
            for i in range(lo, hi - size + 1):
                j = i + size - 1
                if not all(ok[i:j + 1]) or words[i][0] in PARTICULAS or words[j][0] in PARTICULAS:
                    continue
                palabras = [p for w, _, _ in words[i:j + 1] if w not in PARTICULAS for p in _partes(w)]
                p = self._persona_de(palabras)
                if p is None:
                    continue
                if len(palabras) == 1 and len(p.palabras) >= 2 and not TITULO_FIN_RE.search(texto[max(0, words[i][1] - 14):words[i][1]]):
                    continue                     # un apellido suelto solo tras un título («el señor Vaca»)
                if len(palabras) >= 2:
                    i, j = self._extender(p, words, ok, lo, hi, i, j, texto)
                reemplazos.append((words[i][1], words[j][2], p.token))
                self._tramos(words, ok, lo, i, texto, reemplazos)
                self._tramos(words, ok, j + 1, hi, texto, reemplazos)
                return
        # Sin persona conocida: cada tramo entre palabras comunes o institucionales es candidato a revisar.
        grupo: list[tuple[str, int, int]] = []
        for w in words[lo:hi] + [("", 0, 0)]:
            if w[0] and w[0] not in _VACIAS:
                grupo.append(w)
                continue
            while grupo and grupo[-1][0] in PARTICULAS:
                grupo.pop()
            if grupo:
                self._dudosa(texto[grupo[0][1]:grupo[-1][2]], [x for x, _, _ in grupo])
            grupo = []

    def _extender(self, p: _Persona, words, ok, lo, hi, i, j, texto) -> tuple[int, int]:
        """Amplía el tramo de una persona conocida a las palabras vecinas de la misma línea que son suyas o
        desconocidas («Saquicela Jara Martha Fabiola» cuando se conocía «Martha Fabiola Saquicela»), sin cruzar
        palabras comunes, lugares ni otra persona. Lo añadido pasa a ser parte de la persona."""
        def cabe(k: int) -> bool:
            w = words[k][0]
            if w in _VACIAS or w in PARTICULAS or w in LUGARES or len(w) < 3:
                return False
            return not ok[k] or _contenida(set(_partes(w)), p.palabras)

        def misma_linea(a: int, b: int) -> bool:
            return "\n" not in texto[words[a][2]:words[b][1]]
        utiles = lambda a, b: sum(words[k][0] not in PARTICULAS for k in range(a, b + 1))  # noqa: E731
        while i - 1 >= lo and cabe(i - 1) and misma_linea(i - 1, i) and utiles(i - 1, j) <= 6:
            i -= 1
        while j + 1 < hi and cabe(j + 1) and misma_linea(j, j + 1) and utiles(i, j + 1) <= 6:
            j += 1
        nuevas = {x for k in range(i, j + 1) if words[k][0] not in PARTICULAS for x in _partes(words[k][0])}
        if not nuevas <= p.palabras:
            p.palabras |= nuevas
            if len(nuevas) >= len(_palabras(p.forma)):
                p.forma = re.sub(r"\s+", " ", texto[words[i][1]:words[j][2]])
                self.originales[p.token] = p.forma
        return i, j

    def _persona_de(self, palabras: list[str]) -> _Persona | None:
        conj = set(palabras)
        multi = [p for p in self._personas if len(p.palabras) >= 2 and _contenida(conj, p.palabras)]
        if len(conj) >= 2 and multi:
            return max(multi, key=lambda p: len(conj & p.palabras))
        if len(conj) == 1:
            solas = [p for p in self._personas if len(p.palabras) == 1 and _contenida(conj, p.palabras)]
            if solas:
                return solas[0]
            if len(multi) == 1:
                return multi[0]
        return None

    def _dudosa(self, seq: str, folded: list[str]) -> None:
        utiles = [w for w in folded if w not in PARTICULAS]
        if 2 <= len(utiles) <= 6 and not any(w in _VACIAS for w in utiles) and not all(w in LUGARES for w in utiles):
            self.dudosas[re.sub(r"\s+", " ", seq).strip()] += 1

    # ── restauración y control ───────────────────────────────────────────────
    def restaurar(self, valor):
        """Devuelve los datos originales en un texto (o estructura) que trae seudónimos."""
        if isinstance(valor, str):
            return TOKEN_RE.sub(lambda m: self.originales.get(m.group(0), m.group(0)), valor)
        if isinstance(valor, list):
            return [self.restaurar(x) for x in valor]
        if isinstance(valor, dict):
            return {k: self.restaurar(v) for k, v in valor.items()}
        return valor

    def desconocidos(self, texto: str) -> list[str]:
        """Seudónimos que el modelo escribió y que no corresponden a ningún dato de la causa."""
        return sorted({m.group(0) for m in TOKEN_RE.finditer(texto or "") if m.group(0) not in self.originales})

    def resumen(self) -> dict:
        por_tipo = Counter(t.split("_")[0] for t in self.originales)
        return {"por_tipo": dict(sorted(por_tipo.items())), "total": sum(por_tipo.values()),
                "dudosas": sum(self.dudosas.values())}

    def residuos(self, texto: str) -> list[str]:
        """Palabras (de 4 o más letras) de personas conocidas que siguen en un texto ya seudonimizado
        (sin contar los lugares: «Paute» es apellido y también el cantón de la judicatura)."""
        palabras = {w for p in self._personas for w in p.palabras if len(w) >= 4 and w not in LUGARES}
        return sorted({w for w in re.findall(r"[a-z]+", fold(texto)) if w in palabras})
