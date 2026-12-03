"""Gestion del laboratorio (rol Administracion del laboratorio): miembros, roles y acceso. Nunca se borra una cuenta."""
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field,field_validator
import logging
from app.dependencies import get_auth,get_lab,get_power,require
from app.services.auth import ROLE_NAMES,ROLES,PERMISSIONS,Authenticator,User
from app.services.lab import LabDirectory,LabError,ServerPower
router=APIRouter(prefix='/lab',tags=['Laboratorio'])
Role=Literal['admin_lab','calidad','especialista','analista','lector']

class MemberIn(BaseModel):
    email:str=Field(max_length=120,pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
    name:str=Field(min_length=2,max_length=80)
    role:Role
    send_email:bool=True

    @field_validator('name',mode='before')
    @classmethod
    def trim(cls,value):return value.strip() if isinstance(value,str) else value

class RoleIn(BaseModel):
    role:Role

class EnabledIn(BaseModel):
    enabled:bool

def _fail(exc:LabError):return HTTPException(exc.status,exc.message)

def _not_self(user:User,username:str,action:str):
    if user.username==username:raise HTTPException(400,f'No puedes {action} tu propia cuenta')

@router.get('/roles')
def roles(user:User=Depends(require('administrar'))):
    """Roles y lo que permite cada uno, para mostrarlos en la gestion."""
    return [{'role':r,'name':ROLE_NAMES[r],'permissions':sorted(p for p,rs in PERMISSIONS.items() if r in rs)} for r in ROLES]

@router.get('/members')
def members(user:User=Depends(require('administrar')),lab:LabDirectory=Depends(get_lab)):
    try:return lab.list_members()
    except LabError as exc:raise _fail(exc) from None

@router.post('/members',status_code=201)
def create_member(data:MemberIn,user:User=Depends(require('administrar')),lab:LabDirectory=Depends(get_lab)):
    """Crea la cuenta con una contrasena temporal. Se muestra una sola vez; la persona la cambia al entrar."""
    try:member,password=lab.create(str(data.email).lower(),data.name,data.role,data.send_email)
    except LabError as exc:raise _fail(exc) from None
    return {'member':member,'temporary_password':password}

@router.put('/members/{username}/role')
def change_role(username:str,data:RoleIn,user:User=Depends(require('administrar')),lab:LabDirectory=Depends(get_lab),
                auth:Authenticator=Depends(get_auth)):
    _not_self(user,username,'cambiar el rol de')
    try:member=lab.set_role(username,data.role)
    except LabError as exc:raise _fail(exc) from None
    auth.revoke(username)  # su sesion abierta tenia el rol anterior
    return member

@router.put('/members/{username}/enabled')
def set_enabled(username:str,data:EnabledIn,user:User=Depends(require('administrar')),lab:LabDirectory=Depends(get_lab),
                auth:Authenticator=Depends(get_auth)):
    if not data.enabled:_not_self(user,username,'desactivar')
    try:member=lab.set_enabled(username,data.enabled)
    except LabError as exc:raise _fail(exc) from None
    if not data.enabled:auth.revoke(username)
    return member

@router.post('/members/{username}/password')
def reset_password(username:str,user:User=Depends(require('administrar')),lab:LabDirectory=Depends(get_lab),
                   auth:Authenticator=Depends(get_auth)):
    _not_self(user,username,'restablecer la contrasena de')
    try:password=lab.reset_password(username)
    except LabError as exc:raise _fail(exc) from None
    auth.revoke(username)
    return {'temporary_password':password}

@router.get('/servidor')
def server(user:User=Depends(require('administrar')),power:ServerPower=Depends(get_power)):
    """Datos para el panel Servidor: la pagina para encenderlo y el apagado automatico."""
    return {**power.info(),'auto_shutdown':'23:00 (Lima) y tras 60 minutos sin uso'}

@router.post('/servidor/apagar')
def stop_server(user:User=Depends(require('administrar')),power:ServerPower=Depends(get_power)):
    """Detiene la instancia (no la borra). Se vuelve a encender con la pagina de encendido."""
    try:power.stop()
    except LabError as exc:raise _fail(exc) from None
    logging.getLogger('nawia').warning('Servidor apagado desde la app por %s',user.email or user.username)
    return {'ok':True,'power_url':power.power_url}
