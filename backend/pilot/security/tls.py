"""Verified TLS 1.3, optionally with the calling workload's own identity."""
import ssl
import httpx
from ..config import get_settings

def context(*,ca=None,identity=True):
    settings=get_settings()
    ctx=ssl.create_default_context(cafile=ca or settings.service_tls_ca or None)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    if str(ca or settings.service_tls_ca).endswith('ca-and-crl.pem'):
        ctx.verify_flags|=ssl.VERIFY_CRL_CHECK_LEAF
    if identity and settings.service_tls_cert:
        ctx.load_cert_chain(settings.service_tls_cert,settings.service_tls_key)
    return ctx

def client(*,timeout=10,ca=None,identity=True):
    return httpx.Client(verify=context(ca=ca,identity=identity),timeout=timeout,trust_env=False)
