"""Reconocimiento de fechas en documentos judiciales ecuatorianos.

Formatos reconocidos (cada hallazgo declara el suyo):

* ``larga``      — «miércoles 2 de febrero del 2022, a las 16h08», «MARTES 18 DE ENERO DE 2022»,
                   «a los 17 días del mes de febrero de 2022, a las 16 horas con 56 minutos» (actas de citación)
* ``letras``     — «miércoles dos de febrero del dos mil veinte y dos, a partir de las dieciséis horas y ocho minutos»
* ``numerica``   — «08/06/2022 08:11», «8-6-2022», «14.07.2023 15:21:30» (sello de recepción)
* ``iso``        — «2022-06-08», «2022-06-08T08:11»
* ``abreviada``  — «Ene 18 2022  4:48PM» (volcado histórico del SATJE)
* ``romana``     — «26-VI-2019» (notas de reforma normativa: no son hechos de la causa)
* ``compacta``   — «08032022», «300522», «22_02_2022» (solo en nombres de archivo)
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime

MONTHS = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
          "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
ABBR = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9,
        "set": 9, "oct": 10, "nov": 11, "dic": 12}
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
         "xi": 11, "xii": 12}
UNITS = {"cero": 0, "un": 1, "uno": 1, "una": 1, "primero": 1, "primer": 1, "dos": 2, "tres": 3,
         "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11,
         "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16, "diecisiete": 17,
         "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21,
         "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
         "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "cuarenta": 40,
         "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100,
         "ciento": 100, "doscientos": 200, "trescientos": 300, "cuatrocientos": 400,
         "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800,
         "novecientos": 900}
WEEKDAY = r"(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo)"
MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
YEAR_MIN, YEAR_MAX = 1990, 2099


def fold(text: str) -> str:
    """Minúsculas sin tildes, conservando la longitud (las posiciones siguen siendo válidas)."""
    out = []
    for ch in text or "":
        base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)).lower()
        out.append(base if len(base) == 1 else ch.lower()[:1] or " ")
    return "".join(out)


def words_to_int(words: str) -> int | None:
    """«dos mil veinte y dos» → 2022; «veinte y uno» → 21. None si alguna palabra no es numeral."""
    tokens = [t for t in re.split(r"[\s-]+", fold(words).strip()) if t]
    if not tokens:
        return None
    total, current, seen = 0, 0, False
    for tok in tokens:
        if tok == "y":
            continue
        if tok == "mil":
            current = (current or 1) * 1000
            total, current, seen = total + current, 0, True
            continue
        if tok not in UNITS:
            return None
        current += UNITS[tok]
        seen = True
    return total + current if seen else None


def _longest_number(words: list[str], *, from_end: bool, lo: int, hi: int) -> tuple[int, int] | None:
    """Valor del sufijo (o prefijo) más largo de ``words`` que es un numeral dentro de [lo, hi]."""
    for size in range(len(words), 0, -1):
        part = words[-size:] if from_end else words[:size]
        value = words_to_int(" ".join(part))
        if value is not None and lo <= value <= hi:
            return value, size
    return None


def _valid(y: int, m: int, d: int, h: int | None = None, mi: int | None = None) -> datetime | None:
    try:
        return datetime(y, m, d, h or 0, mi or 0) if YEAR_MIN <= y <= YEAR_MAX else None
    except ValueError:
        return None


def _hit(moment: datetime, has_time: bool, raw: str, fmt: str, start: int, end: int, page: int | None) -> dict:
    return {"fecha": moment.strftime("%Y-%m-%d"), "hora": moment.strftime("%H:%M") if has_time else None,
            "texto": raw.strip(), "formato": fmt, "inicio": start, "fin": end, "pagina": page}


LONG_RE = re.compile(
    rf"(?:{WEEKDAY}\s*,?\s*)?(?:a\s+los\s+)?(?P<d>\d{{1,2}})\s+(?:dias\s+del\s+mes\s+)?de\s+(?P<m>{MONTH_RE})\s+de(?:l)?\s+(?P<y>\d{{4}})"
    r"(?:\s*,?\s*a\s+las\s+(?P<h>\d{1,2})\s*(?:h|:|horas?\s+(?:con|y)\s+)\s*(?P<mi>\d{2}))?")
WORDS_RE = re.compile(
    rf"(?P<pre>(?:[a-z]+\s+){{0,6}})(?P<m>{MONTH_RE})\s+del?\s+(?P<y>(?:[a-z]+\s*){{1,7}})")
WORDS_TIME_RE = re.compile(r"^\s*,?\s*a\s+(?:partir\s+de\s+)?las\s+(?P<h>(?:[a-z]+\s+){1,3}?)horas?"
                           r"(?:\s+(?:y|con)\s+(?P<mi>(?:[a-z]+\s+){1,4}?)minutos?)?")
NUMERIC_RE = re.compile(r"(?<![\d/.-])(?P<d>\d{1,2})(?P<sep>[/.-])(?P<m>\d{1,2})(?P=sep)(?P<y>\d{4})(?![\d/-]|\.\d)"
                        r"(?:\s+(?P<h>\d{1,2}):(?P<mi>\d{2}))?")
ISO_RE = re.compile(r"(?<!\d)(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})(?:[ T](?P<h>\d{2}):(?P<mi>\d{2}))?(?!\d)")
ABBR_RE = re.compile(r"\b(?P<m>ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)\s+(?P<d>\d{1,2})\s+(?P<y>\d{4})"
                     r"(?:\s+(?P<h>\d{1,2}):(?P<mi>\d{2})\s*(?P<ap>[ap]m))?")
ROMAN_RE = re.compile(r"(?<![\w-])(?P<d>\d{1,2})-(?P<m>x{0,1}i{1,3}|iv|vi{0,3}|ix|xi{0,2})-(?P<y>\d{4})(?!\d)")


def find_dates(text: str, page: int | None = None) -> list[dict]:
    """Todas las fechas del texto, en orden de aparición, sin solapamientos."""
    folded = fold(text)
    hits: list[dict] = []

    for m in LONG_RE.finditer(folded):
        moment = _valid(int(m["y"]), MONTHS[m["m"]], int(m["d"]), int(m["h"]) if m["h"] else None,
                        int(m["mi"]) if m["mi"] else None)
        if moment:
            hits.append(_hit(moment, bool(m["h"]), text[m.start():m.end()], "larga", m.start(), m.end(), page))

    for m in WORDS_RE.finditer(folded):
        pre = m["pre"].split()
        if len(pre) < 2 or pre[-1] != "de":
            continue
        day = _longest_number(pre[:-1], from_end=True, lo=1, hi=31)
        if not day:
            continue
        year_words = m["y"].split()
        year = _longest_number(year_words, from_end=False, lo=YEAR_MIN, hi=YEAR_MAX)
        if not year:
            continue
        # posición real: desde la primera palabra del día hasta la última palabra del año
        day_words = pre[:-1][-day[1]:]
        start = folded.rfind(day_words[0], m.start(), m.start("m"))
        y_tail = " ".join(year_words[:year[1]])
        end = folded.find(y_tail, m.start("y")) + len(y_tail)
        hour = minute = None
        tm = WORDS_TIME_RE.match(folded[end:end + 120])
        if tm:
            hour = words_to_int(tm["h"])
            minute = words_to_int(tm["mi"]) if tm["mi"] else 0
            if hour is not None and 0 <= hour <= 23 and minute is not None and 0 <= minute <= 59:
                end += tm.end()
            else:
                hour = minute = None
        moment = _valid(year[0], MONTHS[m["m"]], day[0], hour, minute)
        if moment and start >= 0:
            hits.append(_hit(moment, hour is not None, text[start:end], "letras", start, end, page))

    for regex, fmt in ((NUMERIC_RE, "numerica"), (ISO_RE, "iso")):
        for m in regex.finditer(folded):
            moment = _valid(int(m["y"]), int(m["m"]), int(m["d"]), int(m["h"]) if m["h"] else None,
                            int(m["mi"]) if m["mi"] else None)
            if moment:
                hits.append(_hit(moment, bool(m["h"]), text[m.start():m.end()], fmt, m.start(), m.end(), page))

    for m in ABBR_RE.finditer(folded):
        hour = int(m["h"]) if m["h"] else None
        if hour is not None:
            hour = hour % 12 + (12 if m["ap"] == "pm" else 0)
        moment = _valid(int(m["y"]), ABBR[m["m"]], int(m["d"]), hour, int(m["mi"]) if m["mi"] else None)
        if moment:
            hits.append(_hit(moment, hour is not None, text[m.start():m.end()], "abreviada", m.start(), m.end(), page))

    for m in ROMAN_RE.finditer(folded):
        moment = _valid(int(m["y"]), ROMAN.get(m["m"], 0), int(m["d"]))
        if moment:
            hit = _hit(moment, False, text[m.start():m.end()], "romana", m.start(), m.end(), page)
            hit["rol"] = "referencia_normativa"
            hits.append(hit)

    hits.sort(key=lambda h: (h["inicio"], -(h["fin"] - h["inicio"])))
    out, last_end = [], -1
    for h in hits:                       # el hallazgo más largo gana dentro de un mismo tramo
        if h["inicio"] >= last_end:
            out.append(h)
            last_end = h["fin"]
    for h in out:
        h.setdefault("rol", _role(folded, h))
    return out


def _role(folded: str, hit: dict) -> str:
    before = folded[max(0, hit["inicio"] - 60):hit["inicio"]]
    # «R.O.», «Registro Oficial», «reformado/sustituido por…»: con límites de palabra («procesal» no es «R.O.»)
    if re.search(r"(?<![a-z])r\.\s?o\.|registro\s+oficial|\breformad|\bsustituid|\bsuplemento", before):
        return "referencia_normativa"
    return "mencion"


COMPACT_RE = re.compile(r"(?<!\d)(?P<d>\d{2})[_.-]?(?P<m>\d{2})[_.-]?(?P<y>\d{4}|\d{2})(?!\d)")


def date_in_filename(stem: str) -> dict | None:
    """Fecha incrustada en el nombre de un archivo («RAZON (RAZON) 09032022», «300522»)."""
    for m in COMPACT_RE.finditer(stem):
        year = int(m["y"]) + (2000 if len(m["y"]) == 2 else 0)
        moment = _valid(year, int(m["m"]), int(m["d"]))
        if moment and 2000 <= year <= 2099:
            return {"fecha": moment.strftime("%Y-%m-%d"), "hora": None, "texto": m.group(0),
                    "formato": "compacta", "inicio": m.start(), "fin": m.end(), "pagina": None,
                    "rol": "nombre_archivo"}
    return None


def parse_iso(value) -> datetime | None:
    """Fecha del SATJE («2022-06-08 08:07:00.000») o ISO a ``datetime``."""
    s = str(value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
                "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:26], fmt)
        except ValueError:
            continue
    hits = find_dates(s)
    if hits:
        return datetime.strptime(hits[0]["fecha"] + " " + (hits[0]["hora"] or "00:00"), "%Y-%m-%d %H:%M")
    return None
