"""Preparación única del piloto (se ejecuta antes que los demás servicios).

Genera, solo si aún no existen:
1. Una autoridad certificadora (CA) local y un certificado TLS para cada servicio
   que habla HTTPS: la aplicación, Keycloak, el gateway de Fabric y el chaincode.
2. El token con el que la aplicación se identifica ante el gateway de Fabric.
3. Las contraseñas de los usuarios de prueba y el realm de Keycloak con 2 roles.

Nada de esto se versiona: los secretos viven en volúmenes de Docker y las
contraseñas de prueba en storage/security/demo-users.json (ignorado por git).
"""

import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CERTS = Path("/certs")              # volumen de solo lectura para los servicios
CA_DIR = Path("/ca")                # clave privada de la CA: solo la ve este script
EXPORTS = Path("/exports")          # storage/security del equipo anfitrión
REALM_TEMPLATE = Path("/template/realm-legaltechgov.json")
REALM_OUT = Path("/realm/legaltechgov-realm.json")
APP_URL = os.environ.get("APP_PUBLIC_URL", "https://localhost:8443")

# Servicio → nombres DNS válidos en su certificado.
SERVICES = {
    "app": ["app", "localhost"],
    "keycloak": ["keycloak", "localhost"],
    "gateway": ["fabric-gateway"],
    "chaincode": ["fabric-chaincode"],
}
# Usuario de prueba → rol (los dos únicos roles del piloto).
DEMO_USERS = {
    "juez.demo": ("juez", "Juez", "Demo"),
    "juez2.demo": ("juez", "Juez", "Segundo"),
    "admin.demo": ("administrador", "Administrador", "Demo"),
}


def write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def pem_key(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def certificate_authority():
    key_path, cert_path = CA_DIR / "ca.key", CA_DIR / "ca.crt"
    if key_path.exists():
        key = serialization.load_pem_private_key(key_path.read_bytes(), None)
        return key, x509.load_pem_x509_certificate(cert_path.read_bytes())
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LegalTechGov piloto CA")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=825))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    write(key_path, pem_key(key), 0o600)
    write(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def server_certificate(ca_key, ca_cert, service: str, names: list[str]) -> None:
    folder = CERTS / service
    if (folder / "server.crt").exists():
        return
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, names[0])]))
            .issuer_name(ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=397))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    write(folder / "server.crt", cert_pem)
    write(folder / "server.key", pem_key(key))
    if service == "gateway":        # Java lee un almacén PKCS#12
        password = secrets.token_urlsafe(32)
        write(folder / "password", password.encode())
        write(folder / "server.p12", pkcs12.serialize_key_and_certificates(
            b"server", key, cert, [ca_cert], serialization.BestAvailableEncryption(password.encode())))
    if service == "chaincode":      # Fabric conecta con el chaincode externo usando estos datos
        ca_pem = ca_cert.public_bytes(serialization.Encoding.PEM).decode()
        write(folder / "connection.json", json.dumps({
            "address": "fabric-chaincode:9999", "dial_timeout": "10s",
            "tls_required": True, "root_cert": ca_pem}).encode())


def realm() -> None:
    credentials_file = EXPORTS / "demo-users.json"
    credentials = json.loads(credentials_file.read_text()) if credentials_file.exists() else {}
    credentials = {user: credentials.get(user) or secrets.token_urlsafe(18) for user in DEMO_USERS}
    write(credentials_file, json.dumps(credentials, indent=2).encode(), 0o600)

    data = json.loads(REALM_TEMPLATE.read_text(encoding="utf-8"))
    for client in data["clients"]:
        if client["clientId"] == "legaltech-portal":
            client["secret"] = os.environ["OIDC_CLIENT_SECRET"]
            client["redirectUris"] = [APP_URL + "/auth/callback"]
            client["webOrigins"] = [APP_URL]
            client.setdefault("attributes", {})["post.logout.redirect.uris"] = APP_URL + "/pages/workflow.html"
    data["users"] = [
        {"username": user, "enabled": True, "emailVerified": True, "firstName": first, "lastName": last,
         "email": f"{user}@legaltechgov.test", "realmRoles": [role],
         "credentials": [{"type": "password", "value": credentials[user], "temporary": False}]}
        for user, (role, first, last) in DEMO_USERS.items()
    ]
    write(REALM_OUT, json.dumps(data, ensure_ascii=False).encode("utf-8"), 0o644)


def main() -> None:
    ca_key, ca_cert = certificate_authority()
    write(CERTS / "ca.crt", ca_cert.public_bytes(serialization.Encoding.PEM))
    for service, names in SERVICES.items():
        server_certificate(ca_key, ca_cert, service, names)
    if not (CERTS / "fabric.token").exists():
        write(CERTS / "fabric.token", secrets.token_urlsafe(48).encode())
    realm()
    write(EXPORTS / "ca.crt", ca_cert.public_bytes(serialization.Encoding.PEM))
    print("Piloto preparado: certificados, token de Fabric y realm de Keycloak listos.")


if __name__ == "__main__":
    main()
