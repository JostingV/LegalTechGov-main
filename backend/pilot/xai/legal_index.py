"""Índice normativo del COGEP y recuperador (componente "R" del RAG).

* Segmenta el texto oficial del COGEP en artículos (número, título, texto, página).
* Resuelve referencias explícitas de las reglas ("Art. 333.3", "Arts. 53-64").
* Recupera artículos relacionados con BM25: método léxico, determinista y
  explicable (cada resultado indica qué términos coincidieron y con qué peso).
"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .text import document_pages, tokens, normalize

HEADER_PATTERNS = (
    re.compile(r"^https?://\S+\s+P[aá]g\.\s*\d+\s+de\s+\d+\s*$", re.I),
    re.compile(r"^Todos los derechos reservados.*$", re.I),
    re.compile(r"^\s*Piense en el medio ambiente.*$", re.I),
)
ARTICLE_RE = re.compile(r"(?m)^Art\.\s*(\d+)(?:\.(\d+))?\s*\.?\s*[-–]\s*")
# El articulado del COGEP llega al Art. 439; los números mayores que aparecen al
# inicio de línea en las disposiciones reformatorias pertenecen a otras leyes.
MAX_ARTICLE = 439
REFERENCE_RE = re.compile(r"(\d+)(?:\s*[-–]\s*(\d+))?(?:(?:\.|\s+(?:numeral|num\.?)\s*)(\d+))?", re.I)


@dataclass(frozen=True)
class Article:
    number: int
    suffix: str
    title: str
    text: str
    page: int
    page_offsets: tuple[tuple[int, int], ...] = ()

    def numeral_start(self, numeral: str) -> int | None:
        match = re.search(rf"(?m)^[ \t]*{re.escape(numeral)}\.\s", self.text)
        return match.start() if match else None

    def excerpt_page(self, numeral: str = "") -> int:
        offset = self.numeral_start(numeral) if numeral else 0
        return max((page for start, page in self.page_offsets if start <= (offset or 0)), default=self.page)

    @property
    def label(self) -> str:
        return f"Art. {self.number}" + (f".{self.suffix}" if self.suffix else "")

    def excerpt(self, numeral: str = "", limit: int = 700) -> str:
        body = self.text
        if numeral:
            match = re.search(rf"(?m)^[ \t]*{re.escape(numeral)}\.\s", body)
            if match:
                nxt = re.search(r"(?m)^\s*\d+\.\s", body[match.end():])
                body = body[match.start(): match.end() + (nxt.start() if nxt else len(body))]
            else:
                return ""
        body = re.sub(r"\s+", " ", body).strip()
        return body if len(body) <= limit else body[: limit - 1].rsplit(" ", 1)[0] + "…"


@dataclass
class LegalIndex:
    source: str
    source_hash: str
    articles: list[Article]
    _by_number: dict[int, Article] = field(default_factory=dict)
    _df: Counter = field(default_factory=Counter)
    _docs: list[Counter] = field(default_factory=list)
    _avgdl: float = 0.0

    def __post_init__(self) -> None:
        for article in self.articles:
            if not article.suffix and article.number not in self._by_number:
                self._by_number[article.number] = article
        for article in self.articles:
            bag = Counter(tokens(article.title) * 2 + tokens(article.text))
            self._docs.append(bag)
            self._df.update(bag.keys())
        self._avgdl = sum(sum(d.values()) for d in self._docs) / max(1, len(self._docs))

    # ── referencias explícitas ───────────────────────────────────────────
    def get(self, number: int) -> Article | None:
        return self._by_number.get(number)

    def resolve(self, reference: str) -> list[tuple[Article, str]]:
        """'Art. 333.3' → [(Art. 333, '3')]; 'Arts. 53-64' → artículos 53 a 64."""
        found: list[tuple[Article, str]] = []
        if re.search(r"\b(?:cofj|coip|constitucion|ley|codigo civil|codigo de trabajo)\b", normalize(reference)):
            return found
        for match in REFERENCE_RE.finditer(reference or ""):
            start, end, numeral = int(match.group(1)), match.group(2), match.group(3) or ""
            numbers = range(start, min(int(end), start + MAX_ARTICLE) + 1) if end else [start]
            for number in numbers:
                article = self.get(number)
                num = numeral if not end else ""
                if article and (not num or article.numeral_start(num) is not None) and (article, num) not in found:
                    found.append((article, num))
        return found

    # ── recuperación BM25 ────────────────────────────────────────────────
    def search(self, query: str, k: int = 3, k1: float = 1.4, b: float = 0.75, exclude: set[int] | None = None) -> list[dict]:
        terms = list(dict.fromkeys(tokens(query)))
        n = len(self._docs)
        scored = []
        for idx, bag in enumerate(self._docs):
            article = self.articles[idx]
            if exclude and article.number in exclude:
                continue
            dl = sum(bag.values())
            score, matched = 0.0, {}
            for term in terms:
                tf = bag.get(term, 0)
                if not tf:
                    continue
                idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                contribution = idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / self._avgdl))
                score += contribution
                matched[term] = round(contribution, 3)
            if score > 0:
                scored.append((score, article, matched))
        scored.sort(key=lambda item: (-item[0], item[1].number))
        return [
            {"article": a.label, "title": a.title, "page": a.page, "score": round(s, 3),
             "matched_terms": dict(sorted(m.items(), key=lambda kv: -kv[1])), "excerpt": a.excerpt(limit=280),
             "source": self.source, "source_hash": self.source_hash}
            for s, a, m in scored[:k]
        ]

    def describe(self) -> dict:
        return {"source": self.source, "source_hash": self.source_hash, "articles": len(self.articles),
                "retriever": "BM25 (k1=1.4, b=0.75) + resolución directa de referencias"}


def _clean(page_text: str) -> str:
    lines = [ln for ln in page_text.splitlines() if not any(p.match(ln.strip()) for p in HEADER_PATTERNS)]
    return "\n".join(lines)


def build_index(path: Path) -> LegalIndex:
    pages, digest = document_pages(path)
    combined, offsets = "", []
    for number, page in enumerate(pages, 1):
        offsets.append((len(combined), number))
        combined += _clean(page) + "\n"
    # Las disposiciones citan/reforman otras leyes: no pertenecen al articulado.
    boundary = re.search(r"(?im)^[ \t]*DISPOSICIONES[ \t]+(?:GENERALES(?=\s+Primera\b)|TRANSITORIAS|REFORMATORIAS|DEROGATORIAS|FINALES)[ \t]*$", combined)
    if boundary:
        combined = combined[:boundary.start()]
    matches = list(ARTICLE_RE.finditer(combined))
    best: dict[tuple[int, str], Article] = {}
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(combined)
        body = combined[match.end(): end].strip()
        title, _, rest = body.partition(".")
        page = max((p for off, p in offsets if off <= match.start()), default=1)
        text_start = combined.find(rest.strip(), match.end(), end) if rest.strip() else match.end()
        spans = tuple([(0, page)] + [(off - text_start, p) for off, p in offsets if text_start < off < end])
        article = Article(int(match.group(1)), match.group(2) or "", title.strip()[:160], rest.strip(), page, spans)
        if article.number > MAX_ARTICLE:
            continue
        key = (article.number, article.suffix)
        if key not in best:
            best[key] = article
    articles = sorted(best.values(), key=lambda a: (a.number, a.suffix))
    return LegalIndex(source=path.name, source_hash=digest, articles=articles)


_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _cached(path_str: str, digest: str) -> LegalIndex:
    return build_index(Path(path_str))


def get_index(path: Path) -> LegalIndex | None:
    if not path.exists():
        return None
    with _LOCK:
        import hashlib
        try:
            return _cached(str(path), hashlib.sha256(path.read_bytes()).hexdigest())
        except Exception:
            # La falta de fuente se hace explícita; nunca se sustituye por texto inventado.
            return None
