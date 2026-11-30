"""S7 cryptographic boundary tests, with no network or database."""
import base64
import copy
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization
from pilot.integrity.canonical import compute_leaf, record_digest
from pilot.integrity.merkle import inclusion_proof, merkle_root, leaf_hash
from pilot.integrity.portable import verify_bundle
from pilot.integrity.witness import check_receipt
from pilot.security.policy import Principal, Perm
from pilot.integrity.documents import verify_document

class S7CanonicalTests(unittest.TestCase):
    def test_two_stage_hash_matches_s7(self):
        salt='12'*32
        expected=hashlib.sha256(bytes.fromhex(salt)+b'{"a":1,"b":2}').digest()
        self.assertEqual(record_digest({'b':2,'a':1},salt),expected)
        self.assertEqual(compute_leaf({'b':2,'a':1},salt,2),hashlib.sha256(b'\0'+expected).digest())

    def test_jcs_normalizes_numbers_and_negative_zero(self):
        self.assertEqual(record_digest({'n':1.0,'z':-0.0},'00'*32),record_digest({'z':0,'n':1},'00'*32))

    def test_jcs_rejects_non_finite_and_unsafe_integers(self):
        for number in [math.nan,math.inf,-math.inf,2**60]:
            with self.subTest(number=number),self.assertRaises(ValueError):
                record_digest({'n':number},'00'*32)

    def test_salt_is_exactly_256_bits(self):
        for salt in ['','00'*16,'00'*33,'not-hex']:
            with self.subTest(salt=salt),self.assertRaises(ValueError):
                record_digest({},salt)

    def test_legacy_hash_preserved(self):
        self.assertEqual(compute_leaf({'a':1},'00'*16),leaf_hash(bytes(16)+b'{"a":1}'))
        self.assertNotEqual(compute_leaf({'a':1},'00'*32),compute_leaf({'a':1},'00'*32,2))

    def test_unknown_schema_not_silently_accepted(self):
        with self.assertRaises(ValueError): compute_leaf({},'00'*32,3)

class PortableTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.key=ed25519.Ed25519PrivateKey.generate()
        self.pub=Path(self.tmp.name)/'witness.pub'
        self.pub.write_bytes(self.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        digest=record_digest({'a':1},'00'*32)
        leaves=[leaf_hash(digest),leaf_hash(b'other')]
        root=merkle_root(leaves).hex()
        message={'batch_id':'12'*32,'root':root,'record_count':2,'closed_at':'2026-11-24T00:00:00Z'}
        receipt={'message':message,'received_at':'2026-11-24T00:00:01Z','independent':False}
        receipt['signature']=base64.b64encode(self.key.sign(json.dumps(receipt,sort_keys=True,separators=(',',':')).encode())).decode()
        self.bundle={'format':'s7-proof-v2','proof':{'status':'ANCHORED','record_schema_version':2,'record_hash':digest.hex(),
            'leaf_hash':leaves[0].hex(),'leaf_index':0,'tree_size':2,'inclusion_path':[p.hex() for p in inclusion_proof(0,leaves)],
            'merkle_root':root,'batch_key':'0x'+'12'*32,'closed_at':message['closed_at'],'witness_receipt':receipt}}
    def tearDown(self): self.tmp.cleanup()
    def test_valid_portable_proof_has_narrow_claim(self):
        result=verify_bundle(self.bundle,self.pub)
        self.assertTrue(result['valid']); self.assertFalse(result['content_verified'])
    def test_each_commitment_field_is_authenticated(self):
        for field,value in [('leaf_hash','00'*32),('record_hash','00'*32),('leaf_index',1),('tree_size',3),('merkle_root','00'*32),('batch_key','ff'*32),('closed_at','2020-01-01T00:00:00Z')]:
            with self.subTest(field=field):
                changed=copy.deepcopy(self.bundle); changed['proof'][field]=value
                self.assertFalse(verify_bundle(changed,self.pub)['valid'])
    def test_forged_signature_and_untrusted_key_rejected(self):
        changed=copy.deepcopy(self.bundle); changed['proof']['witness_receipt']['signature']='AAAA'
        self.assertFalse(verify_bundle(changed,self.pub)['valid'])
        self.pub.write_bytes(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        self.assertFalse(verify_bundle(self.bundle,self.pub)['valid'])
    def test_pending_or_malformed_proof_not_verified(self):
        self.assertFalse(verify_bundle({},self.pub)['valid'])
        self.bundle['proof']['status']='ANCHOR_PENDING'
        self.assertFalse(verify_bundle(self.bundle,self.pub)['valid'])
    def test_key_rotation_keeps_historical_receipts_verifiable(self):
        old=self.pub.read_bytes()
        new=ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
        self.pub.write_bytes(new+old)
        self.assertTrue(verify_bundle(self.bundle,self.pub)['valid'])
    def test_suppression_has_a_dedicated_role(self):
        for role in ['judicial-user','reviewer','researcher','security-auditor']:
            p=Principal.from_claims({'realm_access':{'roles':[role]}},'bearer')
            self.assertFalse(p.has(Perm.INTEGRITY_SUPPRESS))
        p=Principal.from_claims({'realm_access':{'roles':['data-protection-officer']}},'bearer')
        self.assertTrue(p.has(Perm.INTEGRITY_SUPPRESS))

class DocumentObservationTests(unittest.TestCase):
    def test_original_bytes_are_rechecked_without_rewriting_first_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            doc=Path(folder)/'synthetic.txt'; doc.write_bytes(b'original')
            record={'subject_ref':'synthetic','payload':{'content':{'document_ref':doc.name,
                    'sha256':hashlib.sha256(doc.read_bytes()).hexdigest()}}}
            with patch('pilot.expediente.source.CaseRepository') as repository, patch('pilot.xai.extraction.case_documents',return_value=[doc]):
                repository.return_value.get.return_value=SimpleNamespace(case_number='synthetic')
                self.assertTrue(verify_document(None,record))
                doc.write_bytes(b'altered')
                self.assertFalse(verify_document(None,record))
                doc.unlink()
                self.assertFalse(verify_document(None,record))

if __name__=='__main__': unittest.main()
