"""Pruebas del modo con cuentas (AUTH_MODE=cognito) sin red: tokens firmados con una clave RSA local y Cognito simulado."""
import tempfile,time,unittest
from pathlib import Path
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from app.main import create_app
from app.services.auth import AuthSettings,COOKIE,TokenVerifier
from app.services.lab import LabDirectory,ServerPower
from app.services.login import CognitoLogin
from test_historial import fake_analysis

KEY=rsa.generate_private_key(public_exponent=65537,key_size=2048)
SETTINGS=AuthSettings(mode='cognito',region='us-east-2',user_pool_id='us-east-2_TEST',client_id='cliente',domain='x.auth')
A='a'*32

def token(username,roles,name=None,**over):
    now=int(time.time())
    claims={'sub':username,'cognito:username':username,'name':name or username.title(),'email':f'{username}@lab.test',
            'cognito:groups':list(roles),'aud':'cliente','iss':SETTINGS.issuer,'token_use':'id','iat':now,'exp':now+3600,**over}
    return jwt.encode(claims,KEY,algorithm='RS256',headers={'kid':'k1'})

class FakeCognito:
    def __init__(self):
        self.users={'admin':{'Username':'admin','Enabled':True,'UserStatus':'CONFIRMED','Attributes':[{'Name':'email','Value':'admin@lab.test'},{'Name':'name','Value':'Admin'}]}}
        self.groups={'admin':{'admin_lab'}}
    def list_users_in_group(self,UserPoolId,GroupName,**_):return {'Users':[self.users[u] for u,g in self.groups.items() if GroupName in g]}
    def list_users(self,UserPoolId,**_):return {'Users':list(self.users.values())}
    def admin_get_user(self,UserPoolId,Username):
        u=self.users[Username];return {**u,'UserAttributes':u['Attributes']}
    def admin_list_groups_for_user(self,UserPoolId,Username):return {'Groups':[{'GroupName':g} for g in self.groups.get(Username,())]}
    def admin_create_user(self,UserPoolId,Username,UserAttributes,TemporaryPassword,**_):
        if Username in self.users:
            e=Exception('existe');e.response={'Error':{'Code':'UsernameExistsException'}};raise e
        self.users[Username]={'Username':Username,'Enabled':True,'UserStatus':'FORCE_CHANGE_PASSWORD','Attributes':UserAttributes}
        return {'User':self.users[Username]}
    def admin_add_user_to_group(self,UserPoolId,Username,GroupName):self.groups.setdefault(Username,set()).add(GroupName)
    def admin_remove_user_from_group(self,UserPoolId,Username,GroupName):self.groups[Username].discard(GroupName)
    def admin_enable_user(self,UserPoolId,Username):self.users[Username]['Enabled']=True
    def admin_disable_user(self,UserPoolId,Username):self.users[Username]['Enabled']=False
    def admin_set_user_password(self,UserPoolId,Username,Password,Permanent):pass

def aws_error(code,message=''):
    e=Exception(code);e.response={'Error':{'Code':code,'Message':message}};return e

class FakeLogin:
    """Cognito publico: Correcta1 entra, Temporal1 pide contrasena nueva, la cuenta 'baja' esta desactivada."""
    def initiate_auth(self,ClientId,AuthFlow,AuthParameters):
        assert AuthFlow=='USER_PASSWORD_AUTH'
        email,password=AuthParameters['USERNAME'],AuthParameters['PASSWORD']
        if email.startswith('baja@'):raise aws_error('NotAuthorizedException','User is disabled.')
        if password=='Temporal1':return {'ChallengeName':'NEW_PASSWORD_REQUIRED','Session':'s'*40}
        if password!='Correcta1':raise aws_error('NotAuthorizedException','Incorrect username or password.')
        return {'AuthenticationResult':{'IdToken':token(email.split('@')[0],['analista'])}}
    def respond_to_auth_challenge(self,ClientId,ChallengeName,Session,ChallengeResponses):
        if len(ChallengeResponses['NEW_PASSWORD'])<8:raise aws_error('InvalidPasswordException')
        return {'AuthenticationResult':{'IdToken':token(ChallengeResponses['USERNAME'].split('@')[0],['admin_lab'])}}
    def forgot_password(self,ClientId,Username):
        if Username.startswith('nadie@'):raise aws_error('UserNotFoundException')
    def confirm_forgot_password(self,ClientId,Username,ConfirmationCode,Password):
        if ConfirmationCode!='123456':raise aws_error('CodeMismatchException')

class FakeEc2:
    def __init__(self):self.stopped=[]
    def stop_instances(self,InstanceIds):self.stopped+=InstanceIds

class CognitoModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        web=self.root/'web';web.mkdir();(web/'index.html').write_text('<title>PWA</title>',encoding='utf-8');self.web=web
        self.cognito=FakeCognito();self.ec2=FakeEc2()
    def tearDown(self):self.tmp.cleanup()
    def client(self):
        app=create_app(output=self.root/'api',samples_db=self.root/'m.db',use_hybrid=False,web_dir=self.web,auth_settings=SETTINGS,
                       token_verifier=TokenVerifier(SETTINGS,key_getter=lambda kid:KEY.public_key()),
                       lab_directory=LabDirectory('us-east-2_TEST','us-east-2',client=self.cognito),
                       login_service=CognitoLogin('us-east-2','cliente',client=FakeLogin()),
                       server_power=ServerPower('i-123','us-east-2','https://encender.test',client=self.ec2))
        return TestClient(app,base_url='https://testserver')
    def as_(self,c,username,roles):
        c.cookies.clear()
        r=c.post('/api/session',json={'id_token':token(username,roles)});self.assertEqual(r.status_code,200,r.text)
        return r

    def test_login_cookie_and_public_routes(self):
        with self.client() as c:
            h=c.get('/api/health');self.assertEqual(h.status_code,200);self.assertEqual(h.json()['auth']['mode'],'cognito')
            self.assertEqual(c.get('/api/history').status_code,401)
            self.assertEqual(c.get('/api/session').status_code,401)
            self.assertIn('PWA',c.get('/laboratorio').text)  # pagina de la PWA, no la API /lab
            r=self.as_(c,'ana',['analista'])
            cookie=r.headers['set-cookie'].lower()
            for flag in ('httponly','secure','samesite=lax'):self.assertIn(flag,cookie)
            self.assertEqual(c.get('/api/session').json()['roles'],['analista'])
            self.assertEqual(c.get('/api/history').status_code,200)
            self.assertEqual(c.delete('/api/session').status_code,204)

    def test_rejects_bad_tokens(self):
        bad=[token('x',['lector'],aud='otro'),token('x',['lector'],exp=int(time.time())-600),
             token('x',['lector'],token_use='access'),token('x',['lector'],iss='https://otro'),'a.b.c'*10]
        with self.client() as c:
            for t in bad:self.assertEqual(c.post('/api/session',json={'id_token':t}).status_code,401)
            self.assertEqual(c.post('/api/session',json={'id_token':token('x',[])}).status_code,403)  # sin rol
            self.assertEqual(c.get('/api/history',headers={'Authorization':'Bearer '+token('x',['lector'],aud='otro')}).status_code,401)

    def test_permissions_by_role(self):
        fake_analysis(self.root/'api',A,45)
        with self.client() as c:
            def code(user,roles,method,path,**kw):
                return c.request(method,path,headers={'Authorization':'Bearer '+token(user,roles)},**kw).status_code
            self.assertEqual(code('l',['lector'],'GET','/api/history/xlsx'),403)
            self.assertEqual(code('a',['analista'],'GET','/api/history/xlsx'),200)
            self.assertEqual(code('a',['analista'],'GET',f'/api/results/{A}/cambios'),403)
            self.assertEqual(code('q',['calidad'],'GET',f'/api/results/{A}/cambios'),200)
            self.assertEqual(code('l',['lector'],'POST','/api/analyze',files={'file':('x.jpg',b'x')}),403)
            self.assertEqual(code('a',['analista'],'POST',f'/api/results/{A}/review',json={'centers':[],'reviewer':'Yo'}),403)
            self.assertEqual(code('a',['analista'],'GET','/api/lab/members'),403)
            # La firma es la de la cuenta, no el nombre escrito
            r=c.post(f'/api/results/{A}/review',json={'centers':[{'x':1,'y':1}],'reviewer':'Otra persona'},
                     headers={'Authorization':'Bearer '+token('esp',['especialista'],name='Dra. Rojas')})
            self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['reviewer'],'Dra. Rojas')

    def test_lab_admin_manages_members_and_role_change_closes_session(self):
        with self.client() as c:
            old=token('ana',['analista'])
            self.assertEqual(c.get('/api/history',headers={'Authorization':'Bearer '+old}).status_code,200)
            self.as_(c,'admin',['admin_lab'])
            r=c.post('/api/lab/members',json={'email':'ana@lab.test','name':'Ana','role':'analista','send_email':False})
            self.assertEqual(r.status_code,201,r.text);self.assertTrue(r.json()['temporary_password'])
            self.assertEqual(c.post('/api/lab/members',json={'email':'ana@lab.test','name':'Ana','role':'lector'}).status_code,409)
            self.assertEqual(c.put('/api/lab/members/ana@lab.test/role',json={'role':'lector'}).json()['role'],'lector')
            self.assertEqual(c.put('/api/lab/members/admin/role',json={'role':'lector'}).status_code,400)  # no a si misma
            self.assertEqual(c.put('/api/lab/members/admin/enabled',json={'enabled':False}).status_code,400)
            self.assertEqual(len(c.get('/api/lab/members').json()),2)
        with self.client() as c:
            c.post('/api/session',json={'id_token':token('admin',['admin_lab'])})
            c.put('/api/lab/members/ana@lab.test/enabled',json={'enabled':False})
        with self.client() as c:  # la revocacion se guarda en disco y sobrevive a un reinicio
            app_auth=c.app.state.auth
            self.assertIn('ana@lab.test',app_auth._revoked)

class PasswordLoginTests(CognitoModeTests):
    def test_login_in_the_nawia_screen(self):
        with self.client() as c:
            bad=c.post('/api/session/login',json={'email':'ana@lab.test','password':'otra'})
            self.assertEqual((bad.status_code,bad.json()['detail']),(401,'Correo o contraseña incorrectos'))
            self.assertEqual(c.post('/api/session/login',json={'email':'baja@lab.test','password':'x'}).status_code,403)
            r=c.post('/api/session/login',json={'email':' Ana@Lab.test ','password':'Correcta1'})
            self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['roles'],['analista'])
            self.assertIn('httponly',r.headers['set-cookie'].lower())
            self.assertEqual(c.get('/api/history').status_code,200)

    def test_first_login_and_forgotten_password(self):
        with self.client() as c:
            r=c.post('/api/session/login',json={'email':'bea@lab.test','password':'Temporal1'}).json()
            self.assertEqual(r['challenge'],'nueva_contrasena')
            self.assertEqual(c.get('/api/history').status_code,401)  # aun sin sesion
            weak=c.post('/api/session/new-password',json={'email':'bea@lab.test','session':r['session'],'new_password':'corta'})
            self.assertEqual(weak.status_code,422)
            ok=c.post('/api/session/new-password',json={'email':'bea@lab.test','session':r['session'],'new_password':'NuevaClave1'})
            self.assertEqual(ok.status_code,200,ok.text);self.assertEqual(c.get('/api/session').json()['roles'],['admin_lab'])
            self.assertEqual(c.post('/api/session/forgot',json={'email':'nadie@lab.test'}).json(),{'ok':True})  # no revela si existe
            self.assertEqual(c.post('/api/session/reset',json={'email':'bea@lab.test','code':'000000','new_password':'OtraClave1'}).status_code,400)
            self.assertEqual(c.post('/api/session/reset',json={'email':'bea@lab.test','code':'123456','new_password':'OtraClave1'}).status_code,200)

    def test_stop_server_only_for_lab_admin(self):
        with self.client() as c:
            self.as_(c,'ana',['analista'])
            self.assertEqual(c.post('/api/lab/servidor/apagar').status_code,403)
            self.as_(c,'admin',['admin_lab'])
            self.assertEqual(c.get('/api/lab/servidor').json()['power_url'],'https://encender.test')
            self.assertEqual(c.post('/api/lab/servidor/apagar').status_code,200)
            self.assertEqual(self.ec2.stopped,['i-123'])

class KeyModeTests(unittest.TestCase):
    def test_session_in_key_mode_has_no_account(self):
        with tempfile.TemporaryDirectory() as d:
            with TestClient(create_app(output=Path(d)/'api',samples_db=Path(d)/'m.db',use_hybrid=False,access_key='k')) as c:
                self.assertEqual(c.get('/session').status_code,401)
                r=c.get('/session',headers={'X-Clave':'k'});self.assertFalse(r.json()['authenticated'])
                self.assertEqual(c.get('/health',headers={'X-Clave':'k'}).json()['auth'],{'mode':'clave'})
                self.assertEqual(c.get('/lab/members',headers={'X-Clave':'k'}).status_code,404)



class EntryPointTests(unittest.TestCase):
    def test_api_py_reads_auth_mode_from_environment(self):
        """api.py (lo que arranca systemd) debe tomar AUTH_MODE y COGNITO_* del entorno."""
        import importlib,os,sys
        env={'AUTH_MODE':'cognito','COGNITO_REGION':'us-east-2','COGNITO_USER_POOL_ID':'us-east-2_X','COGNITO_CLIENT_ID':'c','COGNITO_DOMAIN':'d'}
        old={k:os.environ.get(k) for k in env};os.environ.update(env)
        try:
            sys.modules.pop('api',None);api=importlib.import_module('api')
            self.assertTrue(api.app.state.auth.cognito)
        finally:
            for k,v in old.items():
                if v is None:os.environ.pop(k,None)
                else:os.environ[k]=v
            sys.modules.pop('api',None)
if __name__=='__main__':unittest.main(verbosity=2)
