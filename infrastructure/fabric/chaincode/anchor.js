'use strict';
const shim = require('fabric-shim');
const fs = require('node:fs');

class AuditAnchor {
  async Init() { return shim.success(); }
  async Invoke(stub) {
    try {
      const { fcn, params } = stub.getFunctionAndParameters();
      const identity = new shim.ClientIdentity(stub);
      if (identity.getMSPID() !== 'CJMSP') throw new Error('FORBIDDEN_MSP');
      if (fcn === 'consultarRaiz') {
        if (params.length !== 1 || !/^[0-9a-f]{64}$/.test(params[0])) throw new Error('INVALID_BATCH');
        return shim.success(await stub.getState('batch:' + params[0]));
      }
      if (fcn !== 'registrarRaiz') throw new Error('UNKNOWN_OPERATION');
      if (!identity.getID().includes('/CN=User1@cj.legaltech.local::')) throw new Error('FORBIDDEN_WRITER');
      const [batch_id, root, count, closed_at, schema_version] = params;
      if (params.length !== 5 || !/^[0-9a-f]{64}$/.test(batch_id) || !/^[0-9a-f]{64}$/.test(root) ||
          !/^[1-9][0-9]{0,5}$/.test(count) || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(closed_at) ||
          !Number.isFinite(Date.parse(closed_at)) || schema_version !== '2') throw new Error('INVALID_ANCHOR');
      if ((await stub.getState('batch:' + batch_id)).length) throw new Error('BATCH_ALREADY_EXISTS');
      const value = Buffer.from(JSON.stringify({batch_id, root, record_count:Number(count), closed_at,
        schema_version, tx_id:stub.getTxID(), anchored_at:Number(stub.getTxTimestamp().seconds.toString()),
        submitter:'CJMSP:anchor-client'}));
      await stub.putState('batch:' + batch_id, value);
      return shim.success(value);
    } catch (error) { return shim.error(error.message); }
  }
}
module.exports = { AuditAnchor };
if (require.main === module) {
  const ccid = fs.readFileSync('/network/package-id', 'utf8').trim();
  const server = shim.server(new AuditAnchor(), {ccid, address:'0.0.0.0:9999',
    tlsProps:{key:fs.readFileSync('/certs/chaincode/server.key'),cert:fs.readFileSync('/certs/chaincode/server.crt')}});
  server.start();
}
