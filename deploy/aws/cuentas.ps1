<#
Cuentas de NawIA en AWS (Amazon Cognito) y encendido automatico para la feria. Se puede repetir: lo que ya existe se
reutiliza o se actualiza, nada se borra.
  .\deploy\aws\cuentas.ps1                                   crea o actualiza todo
  .\deploy\aws\cuentas.ps1 -Admins "ana@unalm.edu.pe=Ana,bea@unalm.edu.pe=Bea"   ademas crea esas cuentas como admin
                                                             del laboratorio (Cognito les manda por correo una contrasena temporal)
Crea:
  - Grupo de usuarios "nawia-cuentas" (plan Essentials: gratis hasta 10 000 usuarios activos al mes), con login
    administrado en https://<Prefijo>.auth.<region>.amazoncognito.com y la app "nawia-pwa" (PKCE, sin secreto).
  - Un grupo por rol: admin_lab, especialista, calidad, analista, lector.
  - Cuentas de prueba (una por rol, correo @nawia.test, sin correo real). Sus contrasenas quedan SOLO en
    deploy\aws\cuentas-prueba.txt (ignorado por git).
  - Rol de IAM "nawia-servidor" para la instancia: gestionar miembros del grupo de usuarios y SSM (sin claves en el servidor).
  - Programacion "nawia-feria-encender": enciende la instancia el viernes 04/12/2026 a las 07:30 (Lima).
  - Pagina para ENCENDER (Lambda "nawia-encender", URL publica): se entra con la cuenta de la app y solo
    admin_lab enciende. Apagar se hace desde la app (pestana Laboratorio).
  - Si la instancia esta encendida: escribe /etc/nawia/cuentas.env y reinicia la app (activa las cuentas).
#>
param(
  [string]$Region = 'us-east-2',
  [string]$Dominio = 'nawia-unalm.duckdns.org',
  [string]$Prefijo = 'nawia-unalm',
  [string]$Laboratorio = 'Laboratorio UNALM',
  [string]$Admins = '',
  [string]$Feria = '2026-12-04T07:30:00'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$PoolName = 'nawia-cuentas'; $ClientName = 'nawia-pwa'
$Roles = [ordered]@{ admin_lab = "Administraci$([char]0xF3)n del laboratorio"; especialista = 'Especialista'; calidad = 'Calidad'; analista = 'Analista'; lector = 'Lector' }

function Invoke-Aws {
  # Llama al AWS CLI. -Json: parametros como objeto (evita problemas de comillas en PowerShell). Devuelve el JSON leido.
  param([Parameter(Mandatory)][string[]]$Cmd, $Json = $null, [switch]$Quiet)
  $argv = @('--region', $Region, '--output', 'json') + $Cmd
  $tmp = $null
  if ($null -ne $Json) {
    $tmp = [IO.Path]::GetTempFileName()
    [IO.File]::WriteAllText($tmp, ($Json | ConvertTo-Json -Depth 15), (New-Object Text.UTF8Encoding $false))
    $argv += @('--cli-input-json', "file://$tmp")
  }
  $out = & aws @argv 2>&1
  $code = $LASTEXITCODE
  if ($tmp) { Remove-Item $tmp -Force }
  $text = ($out | Out-String).Trim()
  if ($code -ne 0) { if ($Quiet) { return $null }; throw "aws $($Cmd[0..1] -join ' '): $text" }
  if ($text) { return $text | ConvertFrom-Json }
  return $true  # comando correcto sin salida
}
function New-Password {
  # Legible (sin O/0, l/1) y con mayusculas, numeros y minusculas, p. ej. KPW-4827-rtx
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
  $pick = { param($set, $n) $b = New-Object byte[] $n; $rng.GetBytes($b); -join ($b | ForEach-Object { $set[$_ % $set.Length] }) }
  return (& $pick 'ABCDEFGHJKLMNPQRSTUVWXYZ' 3) + '-' + (& $pick '23456789' 4) + '-' + (& $pick 'abcdefghijkmnpqrstuvwxyz' 3)
}

$account = (Invoke-Aws @('sts', 'get-caller-identity')).Account
$instance = (Invoke-Aws @('ec2', 'describe-instances', '--filters', 'Name=tag:Proyecto,Values=nawia', 'Name=instance-state-name,Values=pending,running,stopping,stopped',
  '--query', 'Reservations[0].Instances[0].{id:InstanceId,state:State.Name,ip:PublicIpAddress,profile:IamInstanceProfile.Arn}'))
if (-not $instance -or -not $instance.id) { throw "No hay instancia NawIA en $Region (desplegar.ps1)." }
$ipDashed = if ($instance.ip) { $instance.ip -replace '\.', '-' } else { '' }
$sites = @("https://$Dominio")
if ($ipDashed) { $sites += "https://$ipDashed.sslip.io" }  # respaldo si el dominio falla
$sites += 'http://localhost:5173'                           # desarrollo (npm run dev)

Write-Host '== Grupo de usuarios (Cognito)'
$poolId = (Invoke-Aws @('cognito-idp', 'list-user-pools', '--max-results', '60', '--query', "UserPools[?Name=='$PoolName'].Id | [0]"))
if (-not $poolId) {
  $invite = "Hola:<br><br>Se creo tu cuenta de NawIA ($Laboratorio).<br>Entra en <b>https://$Dominio</b> con este correo y la " +
    "contrasena temporal <b>{####}</b>. Al entrar se te pedira una nueva.<br><br>(usuario: {username})"
  $poolId = (Invoke-Aws @('cognito-idp', 'create-user-pool') -Json ([ordered]@{
    PoolName = $PoolName; UserPoolTier = 'ESSENTIALS'; DeletionProtection = 'ACTIVE'
    UsernameAttributes = @('email'); AutoVerifiedAttributes = @('email'); UsernameConfiguration = @{ CaseSensitive = $false }
    Policies = @{ PasswordPolicy = @{ MinimumLength = 8; RequireUppercase = $true; RequireLowercase = $true; RequireNumbers = $true; RequireSymbols = $false; TemporaryPasswordValidityDays = 7 } }
    AdminCreateUserConfig = @{ AllowAdminCreateUserOnly = $true; InviteMessageTemplate = @{ EmailSubject = 'Tu cuenta de NawIA'; EmailMessage = $invite } }
    Schema = @(@{ Name = 'name'; AttributeDataType = 'String'; Mutable = $true; Required = $true })
    AccountRecoverySetting = @{ RecoveryMechanisms = @(@{ Priority = 1; Name = 'verified_email' }) }
    UserPoolTags = @{ Proyecto = 'nawia' }
  })).UserPool.Id
  Write-Host "   creado $poolId"
} else { Write-Host "   ya existe $poolId" }
$poolArn = "arn:aws:cognito-idp:${Region}:${account}:userpool/$poolId"

Write-Host '== Dominio del login'
$prefix = (Invoke-Aws @('cognito-idp', 'describe-user-pool', '--user-pool-id', $poolId)).UserPool.Domain
if (-not $prefix) {
  # El prefijo es unico en toda la region de AWS: si esta ocupado se prueba con un numero al final.
  foreach ($candidate in @($Prefijo, "$Prefijo-$((Get-Random -Maximum 9999).ToString('0000'))")) {
    if (Invoke-Aws @('cognito-idp', 'create-user-pool-domain', '--domain', $candidate, '--user-pool-id', $poolId, '--managed-login-version', '2') -Quiet) { $prefix = $candidate; break }
  }
  if (-not $prefix) { throw "No se pudo crear el dominio de login '$Prefijo' (puede estar ocupado). Usa -Prefijo otro-nombre." }
}
$authDomain = "$prefix.auth.$Region.amazoncognito.com"
Write-Host "   https://$authDomain"

Write-Host '== App cliente (PWA)'
$client = @{
  UserPoolId = $poolId; ClientName = $ClientName
  IdTokenValidity = 12; AccessTokenValidity = 12; RefreshTokenValidity = 30
  TokenValidityUnits = @{ IdToken = 'hours'; AccessToken = 'hours'; RefreshToken = 'days' }
  ReadAttributes = @('email', 'email_verified', 'name'); WriteAttributes = @('name')
  # USER_PASSWORD_AUTH: el ingreso se hace en la pantalla de NawIA (el servidor y la pagina de encendido pasan la contrasena a Cognito)
  ExplicitAuthFlows = @('ALLOW_USER_PASSWORD_AUTH', 'ALLOW_USER_SRP_AUTH', 'ALLOW_REFRESH_TOKEN_AUTH'); SupportedIdentityProviders = @('COGNITO')
  CallbackURLs = @($sites | ForEach-Object { "$_/auth" }); LogoutURLs = @($sites | ForEach-Object { "$_/" })
  AllowedOAuthFlows = @('code'); AllowedOAuthScopes = @('openid', 'email', 'profile'); AllowedOAuthFlowsUserPoolClient = $true
  PreventUserExistenceErrors = 'ENABLED'; EnableTokenRevocation = $true; AuthSessionValidity = 15
}
$clientId = (Invoke-Aws @('cognito-idp', 'list-user-pool-clients', '--user-pool-id', $poolId, '--max-results', '60', '--query', "UserPoolClients[?ClientName=='$ClientName'].ClientId | [0]"))
if ($clientId) {
  $client.ClientId = $clientId
  Invoke-Aws @('cognito-idp', 'update-user-pool-client') -Json $client | Out-Null
  Write-Host "   actualizada $clientId"
} else {
  $client.GenerateSecret = $false
  $clientId = (Invoke-Aws @('cognito-idp', 'create-user-pool-client') -Json $client).UserPoolClient.ClientId
  Write-Host "   creada $clientId"
}
if (-not (Invoke-Aws @('cognito-idp', 'describe-managed-login-branding-by-client', '--user-pool-id', $poolId, '--client-id', $clientId) -Quiet)) {
  Invoke-Aws @('cognito-idp', 'create-managed-login-branding', '--user-pool-id', $poolId, '--client-id', $clientId, '--use-cognito-provided-values') | Out-Null
  Write-Host '   estilo del login creado'
}

Write-Host '== Roles (grupos)'
$existing = @((Invoke-Aws @('cognito-idp', 'list-groups', '--user-pool-id', $poolId, '--query', 'Groups[].GroupName')))
$precedence = 1
foreach ($role in $Roles.Keys) {
  if ($existing -notcontains $role) {
    Invoke-Aws @('cognito-idp', 'create-group', '--user-pool-id', $poolId, '--group-name', $role, '--description', $Roles[$role], '--precedence', "$precedence") | Out-Null
    Write-Host "   $role"
  }
  $precedence++
}

Write-Host '== Cuentas de prueba (una por rol)'
$file = Join-Path $PSScriptRoot 'cuentas-prueba.txt'
$lines = @()
foreach ($role in $Roles.Keys) {
  $email = "$($role -replace '_lab', '').prueba@nawia.test"
  if (Invoke-Aws @('cognito-idp', 'admin-get-user', '--user-pool-id', $poolId, '--username', $email) -Quiet) {
    Invoke-Aws @('cognito-idp', 'admin-update-user-attributes', '--user-pool-id', $poolId, '--username', $email,
      '--user-attributes', "Name=name,Value=Prueba $($Roles[$role])") | Out-Null  # corrige el nombre visible
    continue
  }
  $password = New-Password
  Invoke-Aws @('cognito-idp', 'admin-create-user', '--user-pool-id', $poolId, '--username', $email, '--message-action', 'SUPPRESS',
    '--user-attributes', "Name=email,Value=$email", 'Name=email_verified,Value=true', "Name=name,Value=Prueba $($Roles[$role])") | Out-Null
  Invoke-Aws @('cognito-idp', 'admin-set-user-password', '--user-pool-id', $poolId, '--username', $email, '--password', $password, '--permanent') | Out-Null
  Invoke-Aws @('cognito-idp', 'admin-add-user-to-group', '--user-pool-id', $poolId, '--username', $email, '--group-name', $role) | Out-Null
  $lines += "{0,-30} {1,-14} {2}" -f $email, $password, $Roles[$role]
  Write-Host "   $email"
}
if ($lines.Count) {
  $header = if (Test-Path $file) { @() } else { @("Cuentas de prueba de NawIA (https://$Dominio). NO subir a git ni compartir por chats publicos.", '') }
  Add-Content -Path $file -Value ($header + $lines) -Encoding UTF8
  Write-Host "   contrasenas guardadas en $file"
}
foreach ($item in ($Admins -split '[,;]+' | Where-Object { $_.Trim() })) {
  # "correo=Nombre" (o solo el correo: el nombre sale de la parte antes de @)
  $email, $name = ($item -split '=', 2) | ForEach-Object { $_.Trim() }
  $email = $email.ToLower()
  if (-not $name) { $name = ($email -split '@')[0] }
  if (Invoke-Aws @('cognito-idp', 'admin-get-user', '--user-pool-id', $poolId, '--username', $email) -Quiet) { Write-Host "   $email ya existe"; continue }
  Invoke-Aws @('cognito-idp', 'admin-create-user', '--user-pool-id', $poolId, '--username', $email, '--desired-delivery-mediums', 'EMAIL',
    '--user-attributes', "Name=email,Value=$email", 'Name=email_verified,Value=true', "Name=name,Value=$name") | Out-Null
  Invoke-Aws @('cognito-idp', 'admin-add-user-to-group', '--user-pool-id', $poolId, '--username', $email, '--group-name', 'admin_lab') | Out-Null
  Write-Host "   $email (admin del laboratorio; invitacion enviada por correo)"
}

Write-Host '== Rol de IAM del servidor'
$trustEc2 = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Principal = @{ Service = 'ec2.amazonaws.com' }; Action = 'sts:AssumeRole' }) }
if (-not (Invoke-Aws @('iam', 'get-role', '--role-name', 'nawia-servidor') -Quiet)) {
  Invoke-Aws @('iam', 'create-role') -Json @{ RoleName = 'nawia-servidor'; Description = 'NawIA: gestion de miembros en Cognito y SSM'
    AssumeRolePolicyDocument = ($trustEc2 | ConvertTo-Json -Depth 10 -Compress); Tags = @(@{ Key = 'Proyecto'; Value = 'nawia' }) } | Out-Null
  Invoke-Aws @('iam', 'attach-role-policy', '--role-name', 'nawia-servidor', '--policy-arn', 'arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore') | Out-Null
  Write-Host '   creado'
}
$cognitoPolicy = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Resource = $poolArn; Action = @(
  'cognito-idp:ListUsers', 'cognito-idp:ListUsersInGroup', 'cognito-idp:AdminGetUser', 'cognito-idp:AdminListGroupsForUser',
  'cognito-idp:AdminCreateUser', 'cognito-idp:AdminAddUserToGroup', 'cognito-idp:AdminRemoveUserFromGroup',
  'cognito-idp:AdminEnableUser', 'cognito-idp:AdminDisableUser', 'cognito-idp:AdminSetUserPassword') },
  @{ Effect = 'Allow'; Action = 'ec2:StopInstances'; Resource = "arn:aws:ec2:${Region}:${account}:instance/$($instance.id)" }) }  # boton "Apagar servidor"
Invoke-Aws @('iam', 'put-role-policy') -Json @{ RoleName = 'nawia-servidor'; PolicyName = 'nawia-cognito'; PolicyDocument = ($cognitoPolicy | ConvertTo-Json -Depth 10 -Compress) } | Out-Null
if (-not (Invoke-Aws @('iam', 'get-instance-profile', '--instance-profile-name', 'nawia-servidor') -Quiet)) {
  Invoke-Aws @('iam', 'create-instance-profile', '--instance-profile-name', 'nawia-servidor') | Out-Null
  Invoke-Aws @('iam', 'add-role-to-instance-profile', '--instance-profile-name', 'nawia-servidor', '--role-name', 'nawia-servidor') | Out-Null
}
if (-not $instance.profile) {
  $ok = $false
  foreach ($try in 1..10) {  # IAM tarda unos segundos en propagar el perfil nuevo
    if (Invoke-Aws @('ec2', 'associate-iam-instance-profile', '--instance-id', $instance.id, '--iam-instance-profile', 'Name=nawia-servidor') -Quiet) { $ok = $true; break }
    Start-Sleep -Seconds 6
  }
  if (-not $ok) { throw 'No se pudo asociar el rol nawia-servidor a la instancia; vuelve a ejecutar el script en un minuto.' }
  Write-Host '   asociado a la instancia'
} elseif ($instance.profile -notlike '*/nawia-servidor') { Write-Warning "La instancia ya tiene otro rol: $($instance.profile)" }

Write-Host '== Encendido automatico de la feria'
$trustScheduler = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Principal = @{ Service = 'scheduler.amazonaws.com' }; Action = 'sts:AssumeRole'
  Condition = @{ StringEquals = @{ 'aws:SourceAccount' = $account } } }) }
$schedRole = Invoke-Aws @('iam', 'get-role', '--role-name', 'nawia-programador') -Quiet
if (-not $schedRole) {
  $schedRole = Invoke-Aws @('iam', 'create-role') -Json @{ RoleName = 'nawia-programador'; Description = 'NawIA: encender la instancia a una hora programada'
    AssumeRolePolicyDocument = ($trustScheduler | ConvertTo-Json -Depth 10 -Compress); Tags = @(@{ Key = 'Proyecto'; Value = 'nawia' }) }
  Start-Sleep -Seconds 10
}
$startPolicy = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Action = 'ec2:StartInstances'; Resource = "arn:aws:ec2:${Region}:${account}:instance/$($instance.id)" }) }
Invoke-Aws @('iam', 'put-role-policy') -Json @{ RoleName = 'nawia-programador'; PolicyName = 'nawia-encender'; PolicyDocument = ($startPolicy | ConvertTo-Json -Depth 10 -Compress) } | Out-Null
$schedule = @{
  Name = 'nawia-feria-encender'; Description = 'Feria UNALM: encender NawIA'; State = 'ENABLED'
  ScheduleExpression = "at($Feria)"; ScheduleExpressionTimezone = 'America/Lima'; FlexibleTimeWindow = @{ Mode = 'OFF' }
  ActionAfterCompletion = 'NONE'
  Target = @{ Arn = 'arn:aws:scheduler:::aws-sdk:ec2:startInstances'; RoleArn = $schedRole.Role.Arn
    Input = (@{ InstanceIds = @($instance.id) } | ConvertTo-Json -Compress); RetryPolicy = @{ MaximumRetryAttempts = 5; MaximumEventAgeInSeconds = 1800 } }
}
$verb = if (Invoke-Aws @('scheduler', 'get-schedule', '--name', 'nawia-feria-encender') -Quiet) { 'update-schedule' } else { 'create-schedule' }
$done = $false
foreach ($try in 1..4) {  # el rol recien creado puede tardar en ser aceptado
  if (Invoke-Aws @('scheduler', $verb) -Json $schedule -Quiet) { $done = $true; break }
  Start-Sleep -Seconds 8
}
if (-not $done) { Invoke-Aws @('scheduler', $verb) -Json $schedule | Out-Null }
Write-Host "   $Feria (America/Lima)"

Write-Host '== Pagina para encender (AWS Lambda, siempre disponible)'
$trustLambda = @{ Version = '2012-10-17'; Statement = @(@{ Effect = 'Allow'; Principal = @{ Service = 'lambda.amazonaws.com' }; Action = 'sts:AssumeRole' }) }
$lambdaRole = Invoke-Aws @('iam', 'get-role', '--role-name', 'nawia-encender') -Quiet
if (-not $lambdaRole) {
  $lambdaRole = Invoke-Aws @('iam', 'create-role') -Json @{ RoleName = 'nawia-encender'; Description = 'NawIA: pagina para encender la instancia'
    AssumeRolePolicyDocument = ($trustLambda | ConvertTo-Json -Depth 10 -Compress); Tags = @(@{ Key = 'Proyecto'; Value = 'nawia' }) }
  Invoke-Aws @('iam', 'attach-role-policy', '--role-name', 'nawia-encender', '--policy-arn', 'arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole') | Out-Null
  Start-Sleep -Seconds 10
}
$powerPolicy = @{ Version = '2012-10-17'; Statement = @(
  @{ Effect = 'Allow'; Action = 'ec2:StartInstances'; Resource = "arn:aws:ec2:${Region}:${account}:instance/$($instance.id)" },
  @{ Effect = 'Allow'; Action = 'ec2:DescribeInstances'; Resource = '*' }) }
Invoke-Aws @('iam', 'put-role-policy') -Json @{ RoleName = 'nawia-encender'; PolicyName = 'nawia-encender'; PolicyDocument = ($powerPolicy | ConvertTo-Json -Depth 10 -Compress) } | Out-Null
$zip = Join-Path ([IO.Path]::GetTempPath()) 'nawia-encender.zip'
Compress-Archive -Path (Join-Path $PSScriptRoot 'encender/lambda_function.py') -DestinationPath $zip -Force
$lambdaEnv = @{ Variables = @{ REGION = $Region; INSTANCE_ID = $instance.id; CLIENT_ID = $clientId; APP_URL = "https://$Dominio" } }
if (Invoke-Aws @('lambda', 'get-function', '--function-name', 'nawia-encender') -Quiet) {
  Invoke-Aws @('lambda', 'update-function-code', '--function-name', 'nawia-encender', '--zip-file', "fileb://$zip") | Out-Null
  Invoke-Aws @('lambda', 'wait', 'function-updated', '--function-name', 'nawia-encender') | Out-Null
  Invoke-Aws @('lambda', 'update-function-configuration') -Json @{ FunctionName = 'nawia-encender'; Environment = $lambdaEnv } | Out-Null
} else {
  $created = $false
  foreach ($try in 1..5) {  # el rol recien creado puede tardar en ser aceptado por Lambda
    if (Invoke-Aws @('lambda', 'create-function', '--function-name', 'nawia-encender', '--runtime', 'python3.12', '--handler', 'lambda_function.handler',
        '--role', $lambdaRole.Role.Arn, '--zip-file', "fileb://$zip", '--timeout', '15', '--memory-size', '256', '--tags', 'Proyecto=nawia',
        '--environment', ($lambdaEnv | ConvertTo-Json -Depth 5 -Compress)) -Quiet) { $created = $true; break }
    Start-Sleep -Seconds 8
  }
  if (-not $created) { throw 'No se pudo crear la funcion Lambda nawia-encender (ver permisos o region).' }
}
Remove-Item $zip -Force
$url = (Invoke-Aws @('lambda', 'get-function-url-config', '--function-name', 'nawia-encender') -Quiet).FunctionUrl
if (-not $url) {
  $url = (Invoke-Aws @('lambda', 'create-function-url-config', '--function-name', 'nawia-encender', '--auth-type', 'NONE')).FunctionUrl
  # URL publica: la pagina pide la cuenta de la app y solo admin_lab enciende.
  Invoke-Aws @('lambda', 'add-permission', '--function-name', 'nawia-encender', '--statement-id', 'url-publica', '--action', 'lambda:InvokeFunctionUrl',
    '--principal', '*', '--function-url-auth-type', 'NONE') | Out-Null
  # Desde oct. 2025 una URL publica pide tambien lambda:InvokeFunction. (Un AWS CLI reciente permitiria limitarlo a la URL
  # con InvokedViaFunctionUrl; da igual: la funcion exige la cuenta de admin_lab para encender.)
  Invoke-Aws @('lambda', 'add-permission', '--function-name', 'nawia-encender', '--statement-id', 'url-publica-invocar', '--action', 'lambda:InvokeFunction',
    '--principal', '*') | Out-Null
}
$url = $url.TrimEnd('/')
Write-Host "   $url"

$envText = @(
  'AUTH_MODE=cognito', "COGNITO_REGION=$Region", "COGNITO_USER_POOL_ID=$poolId", "COGNITO_CLIENT_ID=$clientId",
  "COGNITO_DOMAIN=$authDomain", "NAWIA_LABORATORIO=$Laboratorio", "AWS_DEFAULT_REGION=$Region",
  "NAWIA_INSTANCIA=$($instance.id)", "NAWIA_URL_ENCENDER=$url"
) -join "`n"
@{ region = $Region; user_pool_id = $poolId; client_id = $clientId; login = "https://$authDomain"; sitios = $sites; encender = $url } |
  ConvertTo-Json | Set-Content -Path (Join-Path $PSScriptRoot 'cuentas.json') -Encoding UTF8

Write-Host '== Servidor'
$pem = Join-Path $PSScriptRoot 'nawia-ssh.pem'
if ($instance.state -ne 'running' -or -not (Test-Path $pem)) {
  Write-Host '   La instancia esta apagada: al encenderla, vuelve a ejecutar este script para activar las cuentas en el servidor.'
} else {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($envText + "`n"))
  $remote = "echo $b64 | base64 -d | sudo tee /etc/nawia/cuentas.env >/dev/null && sudo chmod 600 /etc/nawia/cuentas.env && " +
    "if grep -q cuentas.env /etc/systemd/system/nawia.service; then sudo systemctl restart nawia && echo '   cuentas activadas (la app tarda 1-2 min en volver)'; " +
    "else echo '   cuentas.env escrito; se activa con la proxima actualizacion (actualizar.ps1)'; fi"
  & ssh -i $pem -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 "ubuntu@$($instance.ip)" $remote
  if ($LASTEXITCODE -ne 0) { Write-Warning 'No se pudo escribir la configuracion en el servidor (SSH). Vuelve a intentar mas tarde.' }
}
Write-Host ''
Write-Host "Listo. App: https://$Dominio   Encender: $url"
