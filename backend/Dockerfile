# ══════════════════════════════════════════════════════════
#  LegalTechGov — Piloto módulo 06 (API + portal)
#  Imagen mínima: sin Node.js, sin herramientas de desarrollo,
#  usuario sin privilegios, sin recarga en caliente.
# ══════════════════════════════════════════════════════════
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements.lock ./
RUN pip install --no-cache-dir -c requirements.lock -r requirements.txt

RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app

COPY main.py integration.py ./
COPY pilot ./pilot
COPY seed ./seed

USER app
EXPOSE 8443

# HTTPS directo con el certificado emitido por el servicio init (volumen /certs).
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8443", "--no-access-log", \
     "--ssl-certfile", "/certs/app/server.crt", "--ssl-keyfile", "/certs/app/server.key"]
