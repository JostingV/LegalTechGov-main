"""Verify a portable Merkle proof against a separately trusted witness public key."""
from .merkle import leaf_hash, verify_inclusion
from .witness import check_receipt

def verify_bundle(bundle, public_key_file):
    try:
        proof=bundle['proof']
        if bundle['format']!='s7-proof-v2' or proof.get('status')!='ANCHORED':
            return {'valid':False,'reason':'not_anchored'}
        leaf=bytes.fromhex(proof['leaf_hash'])
        checks={}
        if proof.get('record_schema_version')==2:
            checks['record_hash_to_leaf']=leaf_hash(bytes.fromhex(proof['record_hash']))==leaf
        checks['inclusion']=verify_inclusion(leaf,proof['leaf_index'],proof['tree_size'],
            [bytes.fromhex(x) for x in proof['inclusion_path']],bytes.fromhex(proof['merkle_root']))
        receipt=proof.get('witness_receipt') or {}
        expected={'batch_id':proof['batch_key'].removeprefix('0x'),'root':proof['merkle_root'],
                  'record_count':proof['tree_size'],'closed_at':proof.get('closed_at') or receipt.get('message',{}).get('closed_at')}
        checks['trusted_witness_signature']=check_receipt(receipt,expected,public_key_file)
        return {'valid':all(checks.values()),'checks':checks,'content_verified':False,
                'scope':'Commitment membership certified by the trusted witness; no live ledger query'}
    except (KeyError,TypeError,ValueError,IndexError):
        return {'valid':False,'reason':'malformed_bundle'}

if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle')
    parser.add_argument('--witness-public-key',required=True)
    args=parser.parse_args()
    result=verify_bundle(json.loads(Path(args.bundle).read_text()),args.witness_public_key)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result['valid'] else 1)
