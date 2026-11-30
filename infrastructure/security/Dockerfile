FROM python:3.12-slim
RUN pip install --no-cache-dir cryptography==50.0.2
WORKDIR /security
COPY *.py ./
ENTRYPOINT ["python", "/security/authority.py"]
