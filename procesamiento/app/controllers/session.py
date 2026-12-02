"""Sesion con cuenta. El ingreso se hace en la pantalla de NawIA: correo y contrasena llegan aqui y se validan con
Cognito; el ID token resultante queda en una cookie HttpOnly (el codigo de la pagina no puede leerla) que acompana
cada pedido, imagenes incluidas. POST /session acepta tambien un ID token obtenido por otro medio."""
import time
from fastapi import APIRouter,Depends,HTTPException,Request,Response
from pydantic import BaseModel,Field,field_validator
from app.dependencies import get_auth,get_user
from app.services.auth import COOKIE,Authenticator,InvalidToken,User
from app.services.login import CognitoLogin,LoginError
router=APIRouter(tags=['Cuenta'])
EMAIL=r'^[^@\s]+@[^@\s]+\.[^@\s]+$'

class SessionIn(BaseModel):
    id_token:str=Field(min_length=20,max_length=8000)

class EmailIn(BaseModel):
    email:str=Field(max_length=120,pattern=EMAIL)
    @field_validator('email',mode='before')
    @classmethod
    def clean(cls,value):return value.strip().lower() if isinstance(value,str) else value

class LoginIn(EmailIn):
    password:str=Field(min_length=1,max_length=256)

class NewPasswordIn(EmailIn):
    session:str=Field(min_length=20,max_length=4096)
    new_password:str=Field(min_length=8,max_length=256)

class ResetIn(EmailIn):
    code:str=Field(pattern=r'^\d{4,10}$')
    new_password:str=Field(min_length=8,max_length=256)

def _cookie(response,value='',max_age=0):
    response.set_cookie(COOKIE,value,max_age=max_age,path='/',secure=True,httponly=True,samesite='lax')

def _login_service(request:Request)->CognitoLogin:
    service=request.app.state.login
    if service is None:raise HTTPException(400,'Este servidor usa clave de acceso, no cuentas')
    return service

def _open(auth:Authenticator,response:Response,token:str):
    try:user=auth.verify(token)
    except InvalidToken:raise HTTPException(401,'Sesion no valida; vuelve a iniciar sesion') from None
    if not user.roles:raise HTTPException(403,'Tu cuenta aun no tiene un rol en el laboratorio; pide a la administracion que te asigne uno')
    _cookie(response,token,max(60,user.expires_at-int(time.time())))
    return {**user.public(),'lab':auth.settings.lab_name}

def _step(auth,response,result):
    step,value=result
    if step=='nueva_contrasena':return {'challenge':'nueva_contrasena','session':value}
    return _open(auth,response,value)

@router.post('/session')
def login_with_token(data:SessionIn,response:Response,auth:Authenticator=Depends(get_auth)):
    if not auth.cognito:raise HTTPException(400,'Este servidor usa clave de acceso, no cuentas')
    return _open(auth,response,data.id_token)

@router.post('/session/login')
def login(data:LoginIn,response:Response,auth:Authenticator=Depends(get_auth),service:CognitoLogin=Depends(_login_service)):
    """Correo y contrasena. Si es la contrasena temporal, responde challenge='nueva_contrasena' con una sesion corta."""
    try:return _step(auth,response,service.login(data.email,data.password))
    except LoginError as exc:raise HTTPException(exc.status,exc.message) from None

@router.post('/session/new-password')
def new_password(data:NewPasswordIn,response:Response,auth:Authenticator=Depends(get_auth),service:CognitoLogin=Depends(_login_service)):
    try:return _step(auth,response,service.new_password(data.email,data.session,data.new_password))
    except LoginError as exc:raise HTTPException(exc.status,exc.message) from None

@router.post('/session/forgot')
def forgot(data:EmailIn,service:CognitoLogin=Depends(_login_service)):
    try:service.forgot(data.email)
    except LoginError as exc:raise HTTPException(exc.status,exc.message) from None
    return {'ok':True}

@router.post('/session/reset')
def reset(data:ResetIn,service:CognitoLogin=Depends(_login_service)):
    try:service.reset(data.email,data.code,data.new_password)
    except LoginError as exc:raise HTTPException(exc.status,exc.message) from None
    return {'ok':True}

@router.get('/session')
def current(request:Request,user:User=Depends(get_user)):
    return {**user.public(),'lab':request.app.state.auth.settings.lab_name if user.authenticated else ''}

@router.delete('/session',status_code=204)
def logout():
    response=Response(status_code=204)
    _cookie(response)
    return response
