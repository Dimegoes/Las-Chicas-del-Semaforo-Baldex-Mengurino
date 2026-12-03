"""Miembros del laboratorio: cuentas de Amazon Cognito y su rol (un grupo de Cognito por rol).

Un miembro tiene un solo rol. Las cuentas no se borran: se desactivan (quedan en el registro de cambios con su nombre).
El servidor usa su rol de IAM (perfil de instancia) para llamar a Cognito; no guarda claves de AWS.
"""
import secrets
from app.services.auth import ROLE_NAMES,ROLES

class LabError(Exception):
    def __init__(self,status,message):super().__init__(message);self.status=status;self.message=message

ERRORS={'UsernameExistsException':(409,'Ya existe una cuenta con ese correo'),
        'UserNotFoundException':(404,'Cuenta no encontrada'),
        'InvalidParameterException':(400,'Datos no validos para Cognito'),
        'InvalidPasswordException':(400,'La contrasena no cumple la politica'),
        'TooManyRequestsException':(429,'Demasiados pedidos a Cognito; intenta en un momento'),
        'LimitExceededException':(429,'Limite de Cognito alcanzado; intenta mas tarde')}

def temporary_password(length=12):
    """Contrasena temporal legible (sin O/0, l/1): mayusculas, minusculas, numeros y un simbolo. Se cambia al entrar."""
    rnd=secrets.SystemRandom()
    upper='ABCDEFGHJKLMNPQRSTUVWXYZ';lower='abcdefghijkmnpqrstuvwxyz';digits='23456789';symbols='!#%*-_'
    chars=[rnd.choice(upper) for _ in range(3)]+[rnd.choice(digits) for _ in range(3)]+[rnd.choice(symbols)]
    chars+=[rnd.choice(lower) for _ in range(length-len(chars))]
    rnd.shuffle(chars)
    return ''.join(chars)

def _attrs(user):
    return {a['Name']:a['Value'] for a in user.get('Attributes') or user.get('UserAttributes') or []}

def _member(user,role):
    attrs=_attrs(user)
    created=user.get('UserCreateDate')
    return {'username':user['Username'],'email':attrs.get('email',''),'name':attrs.get('name',''),
            'role':role,'role_name':ROLE_NAMES.get(role,'Sin rol'),'enabled':bool(user.get('Enabled',True)),
            'status':user.get('UserStatus',''),'created':created.isoformat(timespec='seconds') if hasattr(created,'isoformat') else created}

class LabDirectory:
    def __init__(self,user_pool_id,region,client=None):
        self.pool=user_pool_id;self.region=region;self._client=client

    @property
    def client(self):
        if self._client is None:
            import boto3
            self._client=boto3.client('cognito-idp',region_name=self.region)
        return self._client

    def _call(self,method,**kwargs):
        try:return getattr(self.client,method)(UserPoolId=self.pool,**kwargs)
        except Exception as exc:
            code=(getattr(exc,'response',None) or {}).get('Error',{}).get('Code','')
            if code in ERRORS:raise LabError(*ERRORS[code]) from exc
            raise LabError(502,f'Cognito no respondio ({code or type(exc).__name__})') from exc

    def _roles(self):
        """Usuario -> rol. Si alguien quedo en dos grupos manda el primero de ROLES (el de mas permisos de gestion)."""
        roles={}
        for role in ROLES:
            token=None
            while True:
                page=self._call('list_users_in_group',GroupName=role,**({'NextToken':token} if token else {}))
                for user in page.get('Users',[]):roles.setdefault(user['Username'],role)
                token=page.get('NextToken')
                if not token:break
        return roles

    def list_members(self):
        roles=self._roles();members=[];token=None
        while True:
            page=self._call('list_users',**({'PaginationToken':token} if token else {}))
            members+=[_member(u,roles.get(u['Username'])) for u in page.get('Users',[])]
            token=page.get('PaginationToken')
            if not token:break
        return sorted(members,key=lambda m:(not m['enabled'],(m['name'] or m['email']).lower()))

    def get(self,username):
        user=self._call('admin_get_user',Username=username)
        groups=self._call('admin_list_groups_for_user',Username=username).get('Groups',[])
        names={g['GroupName'] for g in groups}
        return _member({**user,'Username':user['Username']},next((r for r in ROLES if r in names),None))

    def create(self,email,name,role,send_email=True):
        """Crea la cuenta con una contrasena temporal (se cambia al primer ingreso) y le asigna su rol."""
        if role not in ROLES:raise LabError(400,'Rol desconocido')
        password=temporary_password()
        extra={'DesiredDeliveryMediums':['EMAIL']} if send_email else {'MessageAction':'SUPPRESS'}
        created=self._call('admin_create_user',Username=email,TemporaryPassword=password,
                           UserAttributes=[{'Name':'email','Value':email},{'Name':'email_verified','Value':'true'},
                                           {'Name':'name','Value':name}],**extra)['User']
        self._call('admin_add_user_to_group',Username=created['Username'],GroupName=role)
        return _member(created,role),password

    def set_role(self,username,role):
        if role not in ROLES:raise LabError(400,'Rol desconocido')
        groups=self._call('admin_list_groups_for_user',Username=username).get('Groups',[])
        for group in groups:
            if group['GroupName'] in ROLES and group['GroupName']!=role:
                self._call('admin_remove_user_from_group',Username=username,GroupName=group['GroupName'])
        if role not in {g['GroupName'] for g in groups}:
            self._call('admin_add_user_to_group',Username=username,GroupName=role)
        return self.get(username)

    def set_enabled(self,username,enabled):
        self._call('admin_enable_user' if enabled else 'admin_disable_user',Username=username)
        return self.get(username)

    def reset_password(self,username):
        """Nueva contrasena temporal: la persona la cambia al entrar."""
        password=temporary_password()
        self._call('admin_set_user_password',Username=username,Password=password,Permanent=False)
        return password

class ServerPower:
    """Apagar este servidor desde la app (rol admin_lab). Encenderlo se hace desde la pagina siempre disponible
    (AWS Lambda), porque con el servidor apagado la app tampoco existe."""
    def __init__(self,instance_id,region,power_url='',client=None):
        self.instance_id=instance_id;self.region=region;self.power_url=power_url;self._client=client

    @property
    def client(self):
        if self._client is None:
            import boto3
            self._client=boto3.client('ec2',region_name=self.region)
        return self._client

    def info(self):
        return {'instance':self.instance_id,'power_url':self.power_url}

    def stop(self):
        try:self.client.stop_instances(InstanceIds=[self.instance_id])
        except Exception as exc:
            code=(getattr(exc,'response',None) or {}).get('Error',{}).get('Code','')
            raise LabError(502,f'AWS no apago el servidor ({code or type(exc).__name__})') from exc
