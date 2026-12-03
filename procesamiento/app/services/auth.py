"""Cuentas y roles.

Dos modos (variable AUTH_MODE):
- "clave" (por defecto, modo local de Windows y respaldo): claves de acceso y de especialista como hasta ahora.
- "cognito": cada persona entra con su cuenta de Amazon Cognito. El grupo de Cognito es su rol en el laboratorio.

En modo cognito la app intercambia el codigo de login por un ID token, lo envia a POST /session y el servidor lo
guarda en una cookie HttpOnly. Cada pedido trae la cookie (tambien las imagenes, que no pueden enviar encabezados);
el servidor verifica la firma del token con las claves publicas de Cognito y obtiene nombre y roles.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json,secrets,threading,time,urllib.request
from urllib.parse import parse_qs

ROLES=('admin_lab','calidad','especialista','analista','lector')
ROLE_NAMES={'admin_lab':'Administración del laboratorio','calidad':'Calidad','especialista':'Especialista',
            'analista':'Analista','lector':'Lector'}
# Permiso -> roles que lo tienen. Nadie tiene permiso de borrar placas ni cuentas.
PERMISSIONS={
    'ver':set(ROLES),                                              # placas, imagenes, versiones e historial
    'exportar':{'admin_lab','calidad','especialista','analista'},  # historial en Excel o CSV
    'auditar':{'admin_lab','calidad','especialista'},              # registro de cambios e integridad de cada placa
    'analizar':{'admin_lab','especialista','analista'},            # subir fotos, datos de muestra y UFC
    'revisar':{'especialista'},                                    # revision de especialista (nueva version)
    'administrar':{'admin_lab'},                                   # miembros del laboratorio y sus roles
}
COOKIE='nawia_sesion'

class InvalidToken(Exception):pass

@dataclass(frozen=True)
class User:
    username:str
    name:str
    email:str=''
    roles:tuple=()
    authenticated:bool=True  # False solo en modo clave: no hay cuenta, la firma sigue siendo el nombre escrito
    expires_at:int=0
    issued_at:int=0

    @property
    def permissions(self):
        return sorted({p for p,roles in PERMISSIONS.items() if roles & set(self.roles)})

    def can(self,permission):return bool(PERMISSIONS.get(permission,set()) & set(self.roles))

    def public(self):
        return {'username':self.username,'name':self.name,'email':self.email,'roles':list(self.roles),
                'role_names':[ROLE_NAMES[r] for r in self.roles if r in ROLE_NAMES],
                'permissions':self.permissions,'authenticated':self.authenticated,'expires_at':self.expires_at}

# Modo clave: quien tiene la clave del link puede todo lo de antes (la revision sigue pidiendo la clave de especialista).
KEY_MODE_USER=User(username='clave',name='',roles=ROLES,authenticated=False)

@dataclass
class AuthSettings:
    mode:str='clave'
    region:str=''
    user_pool_id:str=''
    client_id:str=''
    domain:str=''  # dominio de login de Cognito, ej. nawia-unalm.auth.us-east-2.amazoncognito.com
    lab_name:str='Laboratorio UNALM'
    instance_id:str=''  # instancia EC2 de este servidor: habilita "Apagar servidor" en la pestana Laboratorio
    power_url:str=''    # pagina siempre encendida (AWS Lambda) para volver a encenderlo

    @property
    def cognito(self):return self.mode=='cognito'

    @property
    def issuer(self):return f'https://cognito-idp.{self.region}.amazonaws.com/{self.user_pool_id}'

    def public(self):
        """Lo que la app necesita para mandar al login. No contiene secretos (el cliente de Cognito es publico)."""
        if not self.cognito:return {'mode':'clave'}
        return {'mode':'cognito','region':self.region,'client_id':self.client_id,'domain':self.domain,'lab':self.lab_name}

    def validate(self):
        if self.cognito and not (self.region and self.user_pool_id and self.client_id and self.domain):
            raise ValueError('AUTH_MODE=cognito requiere COGNITO_REGION, COGNITO_USER_POOL_ID, COGNITO_CLIENT_ID y COGNITO_DOMAIN')

def _jwks_key_getter(settings,ttl=3600):
    """Claves publicas de Cognito (JWKS), con cache de una hora."""
    import jwt
    cache={'at':0,'keys':{}}
    def get(kid):
        if kid not in cache['keys'] or time.time()-cache['at']>ttl:
            with urllib.request.urlopen(settings.issuer+'/.well-known/jwks.json',timeout=10) as r:
                data=json.load(r)
            cache['keys']={k['kid']:jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(k)) for k in data.get('keys',[])}
            cache['at']=time.time()
        if kid not in cache['keys']:raise InvalidToken('Clave de firma desconocida')
        return cache['keys'][kid]
    return get

class TokenVerifier:
    """Verifica un ID token de Cognito: firma RS256, emisor, audiencia (cliente), uso y vencimiento."""
    def __init__(self,settings:AuthSettings,key_getter=None,leeway=30):
        self.settings=settings;self.key_getter=key_getter or _jwks_key_getter(settings);self.leeway=leeway

    def verify(self,token:str)->User:
        import jwt
        try:
            kid=jwt.get_unverified_header(token).get('kid')
            claims=jwt.decode(token,self.key_getter(kid),algorithms=['RS256'],audience=self.settings.client_id,
                              issuer=self.settings.issuer,leeway=self.leeway,options={'require':['exp','iat','sub']})
        except InvalidToken:raise
        except Exception as exc:raise InvalidToken(str(exc)) from exc
        if claims.get('token_use')!='id':raise InvalidToken('Se esperaba un ID token')
        roles=tuple(r for r in ROLES if r in (claims.get('cognito:groups') or []))
        username=claims.get('cognito:username') or claims['sub']
        return User(username=username,name=claims.get('name') or claims.get('email') or username,
                    email=claims.get('email',''),roles=roles,expires_at=int(claims['exp']),issued_at=int(claims['iat']))

class Authenticator:
    """Decide quien hace cada pedido. Modo clave: la clave del link (o nada, en la PC local). Modo cognito: la cookie
    de sesion o un encabezado Authorization: Bearer con el ID token.
    Al desactivar una cuenta o cambiar su rol se invalidan sus sesiones abiertas (el token emitido antes deja de valer)."""
    PUBLIC_COGNITO=('/health','/session')  # y /session/... (ingreso, contrasena nueva, olvide mi contrasena)
    CACHE_SIZE=512

    def __init__(self,settings:AuthSettings|None=None,access_key=None,verifier=None,revocations_path=None):
        self.settings=settings or AuthSettings();self.settings.validate()
        self.access_key=access_key
        self.verifier=verifier or (TokenVerifier(self.settings) if self.settings.cognito else None)
        self.revocations_path=Path(revocations_path) if revocations_path else None
        self._lock=threading.Lock();self._cache={};self._revoked=self._load_revocations()

    @property
    def cognito(self):return self.settings.cognito

    def is_public(self,path):return self.cognito and (path in self.PUBLIC_COGNITO or path.startswith('/session/'))

    # --- Modo clave ---
    def _key_user(self,scope):
        if not self.access_key:return KEY_MODE_USER
        headers=dict(scope.get('headers') or [])
        supplied=headers.get(b'x-clave',b'').decode('latin-1')
        if not supplied:supplied=parse_qs(scope.get('query_string',b'').decode('latin-1')).get('clave',[''])[0]
        return KEY_MODE_USER if secrets.compare_digest(supplied.encode(),self.access_key.encode()) else None

    # --- Modo cognito ---
    @staticmethod
    def token_from_scope(scope):
        headers=dict(scope.get('headers') or [])
        auth=headers.get(b'authorization',b'').decode('latin-1')
        if auth.lower().startswith('bearer '):return auth[7:].strip()
        for part in headers.get(b'cookie',b'').decode('latin-1').split(';'):
            name,_,value=part.strip().partition('=')
            if name==COOKIE and value:return value
        return ''

    def verify(self,token)->User:
        """Usuario del token, o InvalidToken si la firma, el vencimiento o una revocacion lo invalidan."""
        with self._lock:user=self._cache.get(token)
        if user is None:
            user=self.verifier.verify(token)
            with self._lock:
                if len(self._cache)>=self.CACHE_SIZE:self._cache.clear()
                self._cache[token]=user
        if user.expires_at and user.expires_at+self.verifier.leeway<time.time():raise InvalidToken('Sesion vencida')
        if user.issued_at<self._revoked.get(user.username,0):raise InvalidToken('Sesion cerrada por un cambio en la cuenta')
        return user

    def user(self,scope)->User|None:
        """Usuario del pedido, o None si no esta autorizado."""
        if not self.cognito:return self._key_user(scope)
        token=self.token_from_scope(scope)
        if not token:return None
        try:return self.verify(token)
        except InvalidToken:return None

    def revoke(self,username):
        """Cierra las sesiones abiertas de una cuenta: al volver a entrar recibe su rol actualizado."""
        with self._lock:
            self._revoked[username]=time.time()
            self._cache={t:u for t,u in self._cache.items() if u.username!=username}
            if self.revocations_path:
                self.revocations_path.parent.mkdir(parents=True,exist_ok=True)
                tmp=self.revocations_path.with_suffix('.tmp')
                tmp.write_text(json.dumps(self._revoked),encoding='utf-8');tmp.replace(self.revocations_path)

    def _load_revocations(self):
        if not self.revocations_path or not self.revocations_path.is_file():return {}
        try:return {str(k):float(v) for k,v in json.loads(self.revocations_path.read_text(encoding='utf-8')).items()}
        except (ValueError,AttributeError):return {}
