import httpx
with httpx.Client(transport=httpx.HTTPTransport(uds='/backend/app.sock')) as client:
    client.get('http://localhost/api/health').raise_for_status()
