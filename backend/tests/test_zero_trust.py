"""Security regressions: encryption, token boundaries and concurrent refresh."""
import base64,json,os,tempfile,time,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,MagicMock
import jwt
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric import rsa
from pilot.security import encryption,oidc
from pilot.security.sessions import Session,SessionStore

class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.file=Path(self.temp.name)/'keys.json'
        self.file.write_text(json.dumps({'active':'one','keys':{'one':base64.b64encode(os.urandom(32)).decode()}}))
        self.env=patch.dict(os.environ,{'DATA_KEY_FILE':str(self.file)});self.env.start()
    def tearDown(self): self.env.stop();self.temp.cleanup()
    def test_random_ciphertext_and_roundtrip(self):
        value={'evidence':'confidential synthetic statement'}
        a=encryption.protect(value,'xai');b=encryption.protect(value,'xai')
        self.assertNotEqual(a['ciphertext'],b['ciphertext'])
        self.assertNotIn(value['evidence'],json.dumps(a))
        self.assertEqual(encryption.unprotect(a,'xai'),value)
    def test_corruption_and_cross_column_replay_fail(self):
        value=encryption.protect({'content':'sensitive'},'xai')
        with self.assertRaises(InvalidTag): encryption.unprotect(value,'payload')
        value['ciphertext']=base64.b64encode(b'bad data').decode()
        with self.assertRaises(InvalidTag): encryption.unprotect(value,'xai')
    def test_rotation_reads_old_key_and_writes_new(self):
        old=encryption.protect({'v':1},'test');ring=json.loads(self.file.read_text())
        ring['active']='two';ring['keys']['two']=base64.b64encode(os.urandom(32)).decode();self.file.write_text(json.dumps(ring))
        self.assertEqual(encryption.unprotect(old,'test'),{'v':1})
        self.assertEqual(encryption.protect({'v':2},'test')['kid'],'two')
    def test_missing_key_fails_closed(self):
        sealed=encryption.protect({'v':1},'test')
        with patch.dict(os.environ,{'DATA_KEY_FILE':''}):
            with self.assertRaises(ValueError): encryption.unprotect(sealed,'test')
    def test_suppressed_content_remains_empty(self):
        for value in ({},[],None,''): self.assertEqual(encryption.protect(value,'test'),value)

class TokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    def setUp(self):
        now=int(time.time())
        self.claims={'sub':'test-subject','iat':now,'exp':now+300,'iss':'https://issuer.test','aud':'legaltech-api','typ':'Bearer','jti':'id'}
        settings=SimpleNamespace(oidc_issuer='https://issuer.test',oidc_audience='legaltech-api',oidc_introspection=True,
            token_max_lifetime_seconds=300,oidc_client_id='bff',oidc_client_secret='test',oidc_internal_base='https://issuer.test')
        jwks=MagicMock();jwks.get_signing_key_from_jwt.return_value.key=self.key.public_key()
        response=MagicMock();response.json.return_value={'active':True,'sub':'test-subject'}
        http=MagicMock();http.__enter__.return_value.post.return_value=response
        self.response=response
        self.patches=[patch.object(oidc,'get_settings',return_value=settings),patch.object(oidc,'_jwks_client',return_value=jwks),patch.object(oidc,'tls_client',return_value=http)]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
    def token(self,**changes): return jwt.encode({**self.claims,**changes},self.key,algorithm='RS256')
    def test_valid_profile(self): self.assertEqual(oidc.verify_access_token(self.token())['sub'],'test-subject')
    def test_wrong_issuer(self):
        with self.assertRaisesRegex(oidc.TokenError,'invalid_issuer'):oidc.verify_access_token(self.token(iss='https://other.test'))
    def test_wrong_audience(self):
        with self.assertRaisesRegex(oidc.TokenError,'invalid_audience'):oidc.verify_access_token(self.token(aud='other-api'))
    def test_expired(self):
        with self.assertRaisesRegex(oidc.TokenError,'token_expired'):oidc.verify_access_token(self.token(exp=int(time.time())-60))
    def test_long_lifetime_rejected(self):
        with self.assertRaises(oidc.TokenError):oidc.verify_access_token(self.token(exp=int(time.time())+3600))
    def test_id_token_not_access_token(self):
        with self.assertRaises(oidc.TokenError):oidc.verify_access_token(self.token(typ='ID'))
    def test_revoked_session(self):
        self.response.json.return_value={'active':False}
        with self.assertRaisesRegex(oidc.TokenError,'token_revoked'):oidc.verify_access_token(self.token())
    def test_introspection_subject_must_match(self):
        self.response.json.return_value={'active':True,'sub':'another-user'}
        with self.assertRaises(oidc.TokenError):oidc.verify_access_token(self.token())
    def test_unsigned_and_wrong_algorithm_rejected(self):
        for alg,key in [('none',''),('HS256','synthetic-test-key-at-least-32-bytes')]:
            with self.assertRaises(oidc.TokenError):oidc.verify_access_token(jwt.encode(self.claims,key,algorithm=alg))
    def test_unknown_critical_jws_extension_rejected(self):
        token=jwt.encode(self.claims,self.key,algorithm='RS256',headers={'crit':['unsupported-extension'],'unsupported-extension':True})
        with self.assertRaises(oidc.TokenError):oidc.verify_access_token(token)

class SessionTests(unittest.TestCase):
    def tokens(self,expires):return oidc.TokenSet('access','refresh','id',expires,time.time()+1000)
    def test_refresh_single_use_with_parallel_requests(self):
        session=Session('id',self.tokens(0),'subject',time.time(),time.time())
        def slow_refresh(_):time.sleep(.03);return self.tokens(time.time()+300)
        with patch.object(oidc,'refresh',side_effect=slow_refresh) as refresh:
            with ThreadPoolExecutor(max_workers=8) as pool: list(pool.map(lambda _:session.current_access_token(),range(8)))
            self.assertEqual(refresh.call_count,1)
    def test_idle_and_absolute_expiry(self):
        settings=SimpleNamespace(session_idle_seconds=60,session_max_seconds=120)
        with patch('pilot.security.sessions.get_settings',return_value=settings):
            for field in ('created_at','last_seen'):
                store=SessionStore();s=store.create(self.tokens(time.time()+300),'s');setattr(s,field,time.time()-121)
                self.assertIsNone(store.get(s.session_id))
    def test_login_state_is_single_use(self):
        store=SessionStore();state=store.start_login('v','n','/')
        self.assertIsNotNone(store.finish_login(state));self.assertIsNone(store.finish_login(state))

class PerimeterTests(unittest.TestCase):
    def test_explicit_methods_without_router_internals(self):
        from pilot.security.gateway import known_v1
        def request(method,path):return SimpleNamespace(method=method,url=SimpleNamespace(path=path))
        self.assertTrue(known_v1(request('GET','/api/v1/cases')))
        self.assertFalse(known_v1(request('DELETE','/api/v1/cases')))
        self.assertFalse(known_v1(request('POST','/api/v1/security/status')))
        self.assertTrue(known_v1(request('POST','/api/v1/security/alerts/00000000-0000-0000-0000-000000000000/acknowledge')))
        self.assertFalse(known_v1(request('GET','/api/v1/security/alerts/unknown/acknowledge')))
        self.assertFalse(known_v1(request('GET','/api/v1/cases/unlisted/extra')))
