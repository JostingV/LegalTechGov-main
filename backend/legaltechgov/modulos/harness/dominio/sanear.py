"""Saneamiento del HTML de las providencias del SATJE (campo ``Providencia``) antes de mostrarlo.

Lista blanca: solo etiquetas de texto (p, span, strong, b, em, i, u, br, ul, ol, li) y, de los atributos,
la alineación del párrafo. Se descartan scripts, estilos, enlaces, imágenes, eventos y colores (los
colores fijos del SATJE no se leen en el tema oscuro). El texto se reescapa siempre.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser


PERMITIDAS = {"p", "span", "strong", "b", "em", "i", "u", "br", "ul", "ol", "li"}
VACIAS = {"br"}
DESCARTAR_CONTENIDO = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "head", "title"}
_ALINEACION = re.compile(r"(?:^|;)\s*text-align\s*:\s*(left|right|center|justify)\s*(?:;|$)", re.I)


class _Saneador(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.abiertas: list[str] = []
        self.descartando = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DESCARTAR_CONTENIDO:
            self.descartando += 1
            return
        if self.descartando or tag not in PERMITIDAS:
            return
        estilo = ""
        for k, v in attrs:
            if k.lower() == "style" and v:
                m = _ALINEACION.search(v)
                if m:
                    estilo = f' style="text-align:{m.group(1).lower()}"'
            elif k.lower() == "align" and (v or "").lower() in ("left", "right", "center", "justify"):
                estilo = f' style="text-align:{v.lower()}"'
        self.out.append(f"<{tag}{estilo if tag in ('p', 'span', 'li') else ''}>")
        if tag not in VACIAS:
            self.abiertas.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() in VACIAS and not self.descartando:
            self.out.append(f"<{tag.lower()}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DESCARTAR_CONTENIDO:
            self.descartando = max(0, self.descartando - 1)
            return
        if self.descartando or tag not in PERMITIDAS or tag in VACIAS or tag not in self.abiertas:
            return
        while self.abiertas:                      # cierra también las que quedaron abiertas dentro
            t = self.abiertas.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_data(self, data):
        if not self.descartando:
            self.out.append(html.escape(data, quote=False))

    def resultado(self) -> str:
        while self.abiertas:
            self.out.append(f"</{self.abiertas.pop()}>")
        return "".join(self.out)


def sanear(fragmento: str | None) -> str:
    """HTML seguro para insertar en la hoja (sin scripts, enlaces, eventos ni estilos salvo la alineación)."""
    if not fragmento:
        return ""
    p = _Saneador()
    p.feed(str(fragmento))
    p.close()
    return p.resultado()
