"""Offline aggregate-content verification against the trusted witness receipt."""
from ..integrity.portable import verify_bundle
from ..integrity.canonical import record_digest
from .service import checksum, validate_public


def verify_download(dataset, evidence, public_key_file):
    try:
        bundle = evidence['publication_bundle']
        proof = verify_bundle(bundle, public_key_file)
        record = bundle['record']
        digest = checksum(dataset['data'], dataset['manifest'])
        checks = {**proof.get('checks', {}),
            'public_schema': validate_public(dataset['data'], dataset['manifest']),
            'publication_record': record['record_type'] == 'opendata_published',
            'content_bound_to_publication': digest == evidence['content_hash'] == record['content']['content_hash'],
            'dataset_id_bound': evidence['dataset_id'] == record['content']['dataset_id'],
            'record_digest': record_digest(record, bundle['salt']).hex() == bundle['proof']['record_hash']}
        return {'valid': proof['valid'] and all(checks.values()), 'checks': checks,
                'scope': 'PUBLIC_CONTENT_AND_TRUSTED_WITNESS; no live ledger query'}
    except (KeyError, TypeError, ValueError):
        return {'valid': False, 'reason': 'invalid_public_download'}


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset')
    parser.add_argument('evidence')
    parser.add_argument('--witness-public-key', required=True)
    args = parser.parse_args()
    result = verify_download(json.loads(Path(args.dataset).read_text(encoding='utf-8')),
        json.loads(Path(args.evidence).read_text(encoding='utf-8')), args.witness_public_key)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['valid'] else 1)
