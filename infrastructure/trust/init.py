"""Credenciales de laboratorio persistentes, generadas localmente; nunca al repositorio."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
import json
import secrets
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, ed25519
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

def put(path, data):
    Path(path).write_bytes(data)
    Path(path).chmod(0o644)

def main():
    if Path('/client/ready').exists():
        # Add a dedicated witness credential without rotating existing keys or certificates.
        if not Path('/client/witness.token').exists():
            token=secrets.token_urlsafe(48).encode()
            put('/witness/token',token)
            put('/client/witness.token',token)
        return
    now = datetime.now(timezone.utc)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'LegalTechGov pilot TLS CA')])
    ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
          .not_valid_after(now+timedelta(days=365)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
          .sign(key,hashes.SHA256()))
    ca_pem = ca.public_bytes(serialization.Encoding.PEM)
    token = secrets.token_urlsafe(48).encode()
    witness_token = secrets.token_urlsafe(48).encode()
    for folder, hostname in [('/gateway','fabric-gateway'),('/witness','witness'),('/chaincode','fabric-chaincode')]:
        server_key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,hostname)]))
                .issuer_name(name).public_key(server_key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=365))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName(hostname),x509.DNSName('localhost')]),False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(key,hashes.SHA256()))
        cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        put(folder+'/server.crt',cert_pem)
        put(folder+'/server.key',server_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        put(folder+'/ca.crt',ca_pem)
        if hostname != 'fabric-chaincode':
            put(folder+'/token',witness_token if hostname=='witness' else token)
        if hostname == 'fabric-gateway':
            password=secrets.token_urlsafe(32).encode()
            put(folder+'/password',password)
            put(folder+'/server.p12',pkcs12.serialize_key_and_certificates(b'server',server_key,cert,[ca],serialization.BestAvailableEncryption(password)))
        if hostname == 'fabric-chaincode':
            put(folder+'/connection.json',json.dumps({'address':'fabric-chaincode:9999','dial_timeout':'10s','tls_required':True,'root_cert':ca_pem.decode()}).encode())
    signing = ed25519.Ed25519PrivateKey.generate()
    put('/witness/signing.key',signing.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    put('/client/witness.pub',signing.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    put('/client/ca.crt',ca_pem)
    put('/client/token',token)
    put('/client/witness.token',witness_token)
    put('/client/ready',b'1')

if __name__ == '__main__':
    main()
