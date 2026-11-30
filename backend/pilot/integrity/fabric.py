"""Fabric Gateway Java adapter. HTTPS with certificate verification; no deployment in reads."""
from pathlib import Path
import ssl
import httpx
from .anchor import AnchorReceipt, AnchorUnavailable, OnChainRoot

class FabricAnchor:
    name = 'hyperledger-fabric-raft'
    backend = 'fabric'

    def __init__(self, settings):
        self.settings = settings

    def _request(self, method, path, body=None):
        if not self.settings.fabric_gateway_url.startswith('https://'):
            raise AnchorUnavailable('fabric_https_required')
        try:
            from ..security.tls import context as tls_context
            context = tls_context(ca=self.settings.blockchain_tls_ca)
            token = Path(self.settings.blockchain_token_file).read_text().strip()
            with httpx.Client(verify=context, timeout=55, trust_env=False) as client:
                response = client.request(method,self.settings.fabric_gateway_url.rstrip('/')+path,
                                          json=body,headers={'Authorization':'Bearer '+token})
            if response.status_code == 404:
                return None
            if response.status_code in (403,409,422):
                raise AnchorUnavailable('fabric_rejected:'+response.json().get('error','unknown'))
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError,OSError,ValueError) as exc:
            raise AnchorUnavailable('fabric_gateway_unavailable') from exc

    def anchor(self, batch_key, root_hex, record_count, *, closed_at=None, schema_version=2):
        data = self._request('POST','/roots',{'batch_id':batch_key.removeprefix('0x'), 'root':root_hex,
            'record_count':record_count,'closed_at':closed_at,'schema_version':str(schema_version)})
        if not data or data.get('root') != root_hex or data.get('record_count') != record_count:
            raise AnchorUnavailable('invalid_fabric_receipt')
        return AnchorReceipt(data['tx_id'],int(data['block_number']),0,'auditanchor',
                             backend='fabric',channel=data['channel'])

    def lookup(self, batch_key):
        data=self._request('GET','/roots/'+batch_key.removeprefix('0x'))
        if data is None:
            return None
        return OnChainRoot(data['root'],int(data['record_count']),int(data['anchored_at']),
            data['submitter'],'auditanchor',0,backend='fabric',channel=data['channel'],
            closed_at=data['closed_at'],schema_version=int(data['schema_version']),
            tx_hash=data['tx_id'],block_number=int(data['block_number']))

    def status(self):
        try:
            return {'adapter':self.name,'backend':'fabric',**(self._request('GET','/status') or {})}
        except AnchorUnavailable as exc:
            return {'adapter':self.name,'backend':'fabric','available':False,'reason':str(exc)}
