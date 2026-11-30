"""Privacy, query-guardian, priority and distribution contract regressions."""
import hashlib
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from pydantic import ValidationError
from pilot.workflow.batches import Criteria, BatchRequest, priority
from pilot.opendata.service import aggregate, manifest, validate_public, distribution_bytes, dcat
from pilot.security.gateway import public_opendata, known_v1
from pilot.workflow.contracts import validate_output


class GuardianTests(unittest.TestCase):
    def test_judge_filters_and_arbitrary_fields_rejected(self):
        for field in ('judge', 'juez', 'LoginJuez', 'group_by', 'case_refs', 'filters'):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                Criteria.model_validate({'kind': 'SAMPLE', field: 'target'})

    def test_neutral_criteria_require_matching_parameters(self):
        for value in ({'kind':'UNIT'}, {'kind':'SAMPLE','unit':'1'}, {'kind':'PERIOD'},
                      {'kind':'PERIOD','start':'2026-02-02','end':'2026-01-01'}):
            with self.assertRaises(ValidationError): Criteria.model_validate(value)

    def test_required_random_sample_and_size_bounds(self):
        for field, value in [('size',0),('size',201),('random_percent',0),('random_percent',101)]:
            with self.assertRaises(ValidationError): Criteria.model_validate({field:value})

    def test_reason_cannot_be_whitespace(self):
        with self.assertRaises(ValidationError): BatchRequest(reason='     ')

    def test_two_hundred_priorities_have_explanations(self):
        states = ['INCUMPLE', 'ALERTA', 'NO_EVALUABLE', 'CUMPLE']
        result = [priority({'rule_results':[{'regla': 'R-'+str(i), 'estado':states[i%4]}]}) for i in range(200)]
        self.assertEqual(len(result),200)
        self.assertTrue(all(r['reason'] and r['rules'][0]['rule_id'] for r in result))
        self.assertEqual([priority({'rule_results':[{'regla':'r','estado':s}]})['rank'] for s in states], [0,1,2,3])

    def test_no_evaluation_is_not_reported_as_compliance(self):
        self.assertIn('Sin evaluación', priority(None)['reason'])


class PrivacyTests(unittest.TestCase):
    def ev(self, state='CUMPLE', **extra): return {'rule_results':[{'estado':state}], **extra}

    def test_small_cells_are_not_released(self): self.assertEqual(aggregate([self.ev()]*4),[])

    def test_threshold_and_rounding(self):
        self.assertEqual(aggregate([self.ev()]*9), [{'process':'141','outcome':'DENTRO_PLAZO','cases_rounded':5}])

    def test_complementary_suppression_has_no_total(self):
        result = aggregate([self.ev()]*8+[self.ev('ALERTA')]*2)
        self.assertEqual(len(result),1)
        self.assertEqual(set(result[0]), {'process','outcome','cases_rounded'})

    def test_no_identifiers_or_source_text_can_enter(self):
        result=aggregate([self.ev(case_ref='secret', juez='name', text='=HYPERLINK(attack)')]*5)
        self.assertNotIn('secret',json.dumps(result)); self.assertNotIn('name',json.dumps(result))
        self.assertNotIn('HYPERLINK',json.dumps(result))

    def test_public_allowlist_fails_closed(self):
        valid=aggregate([self.ev()]*5)
        self.assertTrue(validate_public(valid,manifest()))
        for extra in ({'judge':'x'},{'cases_rounded':True},{'cases_rounded':4},{'outcome':'<script>'}):
            self.assertFalse(validate_public([{**valid[0],**extra}],manifest()))

    def test_metadata_cannot_publish_user_free_text(self):
        self.assertFalse(validate_public(aggregate([self.ev()]*5),{**manifest(),'title':'private'}))

    def test_distribution_byte_hashes_and_jsonld_terms(self):
        row={'id':'00000000-0000-0000-0000-000000000001','version':1,'published_at':datetime.now(timezone.utc),
             'data':aggregate([self.ev()]*5),'manifest':manifest()}
        document=dcat(row,'https://localhost:8443')
        self.assertEqual(document['@type'],'dcat:Dataset')
        for fmt,d in zip(['json','csv'],document['dcat:distribution']):
            raw=distribution_bytes(row,fmt)
            self.assertEqual(len(raw),d['dcat:byteSize'])
            self.assertEqual(hashlib.sha256(raw).hexdigest(),d['spdx:checksum']['spdx:checksumValue'])
        self.assertEqual(distribution_bytes(row,'csv').splitlines()[0],b'process,outcome,cases_rounded')


class NewPerimeterTests(unittest.TestCase):
    def request(self, method, path): return SimpleNamespace(method=method,url=SimpleNamespace(path=path))
    def test_catalog_is_public_read_only(self):
        path='/api/public/opendata/catalog'
        self.assertTrue(public_opendata(self.request('GET',path)))
        for method in ('POST','PUT','DELETE'): self.assertFalse(public_opendata(self.request(method,path)))
    def test_unknown_public_routes_and_formats_are_not_exempt(self):
        for path in ('/api/public/opendata/datasets','/api/public/opendata/catalog/private',
                     '/api/public/opendata/datasets/00000000-0000-0000-0000-000000000001/provenance'):
            self.assertFalse(public_opendata(self.request('GET',path)))
    def test_governance_and_runs_have_explicit_method_policy(self):
        self.assertTrue(known_v1(self.request('POST','/api/v1/workflow-runs')))
        self.assertFalse(known_v1(self.request('DELETE','/api/v1/workflow-runs')))
        self.assertTrue(known_v1(self.request('POST','/api/v1/opendata/datasets/x/reviews')))
        self.assertFalse(known_v1(self.request('GET','/api/v1/opendata/datasets/x/reviews')))


class ContractTests(unittest.TestCase):
    def test_invalid_agent_output_cannot_be_checkpointed(self):
        for value in ({'activities':'5','case_source_root':'hash'}, {'activities':True,'case_source_root':'hash'},
                      {'activities':5}, {'activities':5,'case_source_root':'hash','extra':'private'}):
            with self.assertRaises(ValueError): validate_output('expediente-ingestion',value)


if __name__=='__main__':unittest.main()
