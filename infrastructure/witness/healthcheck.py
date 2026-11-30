import json,ssl,urllib.request
ctx=ssl.create_default_context(cafile='/identity/ca-and-crl.pem')
ctx.minimum_version=ssl.TLSVersion.TLSv1_3
ctx.load_cert_chain('/identity/service.crt','/identity/service.key')
with urllib.request.urlopen('https://localhost:8443/status',context=ctx,timeout=3) as response:
    assert json.load(response).get('available') is True
