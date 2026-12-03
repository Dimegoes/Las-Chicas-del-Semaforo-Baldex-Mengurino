"""Ingreso con correo y contrasena desde la pantalla de NawIA (sin la pagina de Cognito).

La contrasena llega por HTTPS y se entrega a Cognito en el mismo pedido: el servidor no la guarda ni la escribe en
ningun registro. Cognito sigue guardando las contrasenas y bloquea los intentos repetidos.
Pasos posibles: ingreso normal, contrasena nueva obligatoria (primera vez con la temporal) y "olvide mi contrasena"
(codigo por correo).
"""

class LoginError(Exception):
    def __init__(self,status,message):super().__init__(message);self.status=status;self.message=message

WRONG=(401,'Correo o contraseña incorrectos')
POLICY='La contraseña debe tener al menos 8 caracteres, con mayúscula, minúscula y número'
ERRORS={
    'NotAuthorizedException':WRONG,
    'UserNotFoundException':WRONG,
    'UserNotConfirmedException':(403,'La cuenta aún no está confirmada; habla con la administración del laboratorio'),
    'PasswordResetRequiredException':(403,'Debes crear una contraseña nueva: usa «¿Olvidaste tu contraseña?»'),
    'InvalidPasswordException':(400,POLICY),
    'CodeMismatchException':(400,'El código no es correcto'),
    'ExpiredCodeException':(400,'El código venció; pide uno nuevo'),
    'LimitExceededException':(429,'Demasiados intentos; espera unos minutos'),
    'TooManyRequestsException':(429,'Demasiados intentos; espera unos minutos'),
    'TooManyFailedAttemptsException':(429,'Demasiados intentos; espera unos minutos'),
    'InvalidParameterException':(400,'Datos no válidos'),
}

class CognitoLogin:
    def __init__(self,region,client_id,client=None):
        self.region=region;self.client_id=client_id;self._client=client

    @property
    def client(self):
        if self._client is None:
            # Estas llamadas de Cognito son publicas (no usan credenciales de AWS): se envian sin firmar.
            import boto3
            from botocore import UNSIGNED
            from botocore.config import Config
            self._client=boto3.client('cognito-idp',region_name=self.region,config=Config(signature_version=UNSIGNED))
        return self._client

    def _call(self,method,overrides=None,**kwargs):
        try:return getattr(self.client,method)(ClientId=self.client_id,**kwargs)
        except Exception as exc:
            error=(getattr(exc,'response',None) or {}).get('Error',{})
            code=error.get('Code','')
            if code=='NotAuthorizedException' and 'disabled' in (error.get('Message') or '').lower():
                raise LoginError(403,'Tu cuenta está desactivada; habla con la administración del laboratorio') from exc
            if code in (overrides or {}):raise LoginError(*overrides[code]) from exc
            if code in ERRORS:raise LoginError(*ERRORS[code]) from exc
            raise LoginError(502,f'El servicio de cuentas no respondió ({code or type(exc).__name__})') from exc

    @staticmethod
    def _result(response):
        """('ok', id_token) o ('nueva_contrasena', session)."""
        if response.get('ChallengeName')=='NEW_PASSWORD_REQUIRED':return 'nueva_contrasena',response['Session']
        token=(response.get('AuthenticationResult') or {}).get('IdToken')
        if token:return 'ok',token
        raise LoginError(400,f"Paso de ingreso no soportado ({response.get('ChallengeName','')})")

    def login(self,email,password):
        return self._result(self._call('initiate_auth',AuthFlow='USER_PASSWORD_AUTH',
                                       AuthParameters={'USERNAME':email,'PASSWORD':password}))

    def new_password(self,email,session,new_password):
        expired={'NotAuthorizedException':(401,'Pasó demasiado tiempo; vuelve a ingresar con la contraseña temporal')}
        return self._result(self._call('respond_to_auth_challenge',expired,ChallengeName='NEW_PASSWORD_REQUIRED',Session=session,
                                       ChallengeResponses={'USERNAME':email,'NEW_PASSWORD':new_password}))

    def forgot(self,email):
        """Envia un codigo al correo. No revela si la cuenta existe."""
        try:self._call('forgot_password',Username=email)
        except LoginError as exc:
            if exc.status!=401:raise

    def reset(self,email,code,new_password):
        self._call('confirm_forgot_password',{'NotAuthorizedException':(400,'No se pudo cambiar la contraseña; pide un código nuevo')},
                   Username=email,ConfirmationCode=code,Password=new_password)
