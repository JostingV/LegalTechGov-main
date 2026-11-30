FROM python:3.12-slim
RUN pip install --no-cache-dir cryptography==46.0.3
WORKDIR /service
COPY witness.py healthcheck.py ./
RUN mkdir /witness /tls
EXPOSE 8443
HEALTHCHECK --interval=20s --timeout=5s CMD python /service/healthcheck.py
ENTRYPOINT ["python", "/service/witness.py"]
