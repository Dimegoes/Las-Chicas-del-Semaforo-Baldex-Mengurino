<#
Crea NawIA en AWS EC2 (Ubuntu 24.04, solo CPU) con el AWS CLI ya configurado (aws configure).
Crea, con la etiqueta Proyecto=nawia: par de claves SSH, grupo de seguridad (80/443 abiertos, 22 solo tu IP),
la instancia con user-data.sh, su disco cifrado (EBS con la clave administrada por AWS, sin costo extra)
y una IP elastica (el link no cambia al apagar y encender).

Uso (PowerShell, desde la raiz del repositorio):
  .\deploy\aws\desplegar.ps1
  .\deploy\aws\desplegar.ps1 -Repo https://github.com/Dimegoes/Las-Chicas-del-Semaforo-Baldex-Mengurino.git -Rama feat/ia-oficial-auditoria
Para borrarlo todo: .\deploy\aws\eliminar.ps1 -Confirmar
#>
param(
  [string]$Region = 'us-east-1',
  [string]$Tipo = 'm7i-flex.large',  # 2 vCPU, 8 GB RAM; incluido en el plan gratuito de cuentas nuevas
  [string]$Repo = 'https://github.com/renzo022010/Las-Chicas-del-Semaforo-Baldex-Mengurino.git',
  [string]$Rama = 'codex/mvp-colonias',
  [int]$DiscoGB = 30,
  [int]$EsperaMinutos = 35
)
$ErrorActionPreference = 'Stop'
$nombre = 'nawia'
$tags = "{Key=Proyecto,Value=$nombre}"

function Invoke-Aws {
  $out = & aws --region $Region --output text @args
  if ($LASTEXITCODE -ne 0) { throw "Fallo: aws $($args -join ' ')" }
  return $out
}
function Test-Aws {  # para consultas que pueden fallar sin que sea un error (recurso inexistente)
  $out = & aws --region $Region --output text @args 2>$null
  if ($LASTEXITCODE -ne 0) { return $null }
  return $out
}

Write-Host "Cuenta AWS: $(Invoke-Aws sts get-caller-identity --query Account) · region $Region · $Tipo"

$existente = Invoke-Aws ec2 describe-instances --filters "Name=tag:Proyecto,Values=$nombre" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId'
if ($existente) { throw "Ya existe una instancia NawIA ($existente). Enciendela con: aws ec2 start-instances --instance-ids $existente --region $Region" }

$ami = Invoke-Aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id --query Parameter.Value
$miIp = (Invoke-RestMethod https://checkip.amazonaws.com).Trim()
Write-Host "Ubuntu 24.04: $ami · tu IP para SSH: $miIp"

# Par de claves SSH (la clave privada se guarda junto a este script y no se sube a Git)
$pem = Join-Path $PSScriptRoot 'nawia-ssh.pem'
if (-not (Test-Aws ec2 describe-key-pairs --key-names $nombre)) {
  $material = Invoke-Aws ec2 create-key-pair --key-name $nombre --key-type ed25519 --tag-specifications "ResourceType=key-pair,Tags=[$tags]" --query KeyMaterial
  [IO.File]::WriteAllText($pem, (($material -join "`n") + "`n"))
  icacls $pem /inheritance:r /grant:r "$($env:USERNAME):R" | Out-Null
  Write-Host "Clave SSH guardada en $pem"
} elseif (-not (Test-Path $pem)) {
  Write-Warning "El par de claves '$nombre' ya existe en AWS pero no esta $pem; no podras entrar por SSH (el link igual funciona)."
}

# Grupo de seguridad en la VPC por defecto
$vpc = Invoke-Aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId'
if ($vpc -eq 'None') { throw 'No hay VPC por defecto en esta region. Creala con: aws ec2 create-default-vpc' }
$sg = Invoke-Aws ec2 describe-security-groups --filters "Name=group-name,Values=$nombre" "Name=vpc-id,Values=$vpc" --query 'SecurityGroups[0].GroupId'
if ($sg -eq 'None') {
  $sg = Invoke-Aws ec2 create-security-group --group-name $nombre --description 'NawIA: HTTP/HTTPS publico y SSH solo del administrador' --vpc-id $vpc --tag-specifications "ResourceType=security-group,Tags=[$tags]" --query GroupId
}
foreach ($regla in @(@{p=80;c='0.0.0.0/0'}, @{p=443;c='0.0.0.0/0'}, @{p=22;c="$miIp/32"})) {
  Test-Aws ec2 authorize-security-group-ingress --group-id $sg --protocol tcp --port $regla.p --cidr $regla.c | Out-Null  # ya existente: se ignora
}

# user-data con el repositorio y la rama elegidos (finales de linea LF: bash no acepta CRLF)
$texto = (Get-Content (Join-Path $PSScriptRoot 'user-data.sh') -Raw) -replace "`r`n", "`n"
$texto = $texto -replace '(?m)^REPO_URL=.*$', "REPO_URL=`"$Repo`"" -replace '(?m)^RAMA=.*$', "RAMA=`"$Rama`""
$userData = Join-Path ([IO.Path]::GetTempPath()) 'nawia-user-data.sh'
[IO.File]::WriteAllText($userData, $texto, [Text.UTF8Encoding]::new($false))

$id = Invoke-Aws ec2 run-instances --image-id $ami --instance-type $Tipo --key-name $nombre --security-group-ids $sg `
  --user-data "file://$userData" `
  --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=$DiscoGB,VolumeType=gp3,Encrypted=true,DeleteOnTermination=true}" `
  --metadata-options 'HttpTokens=required,HttpEndpoint=enabled' `
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$nombre},$tags]" "ResourceType=volume,Tags=[$tags]" `
  --query 'Instances[0].InstanceId'
Write-Host "Instancia $id creada; esperando que arranque..."
Invoke-Aws ec2 wait instance-running --instance-ids $id

$eip = Invoke-Aws ec2 allocate-address --domain vpc --tag-specifications "ResourceType=elastic-ip,Tags=[$tags]" --query '[AllocationId,PublicIp]'
$alloc, $ip = $eip -split '\s+'
Invoke-Aws ec2 associate-address --instance-id $id --allocation-id $alloc | Out-Null
$dominio = ($ip -replace '\.', '-') + '.sslip.io'
Write-Host "IP elastica $ip · dominio https://$dominio"
Write-Host "Instalando (15-25 min: librerias, 2,5 GB de modelos y certificado HTTPS). Puedes cerrar esta ventana; el servidor sigue solo."

$limite = (Get-Date).AddMinutes($EsperaMinutos)
$listo = $null
while ((Get-Date) -lt $limite) {
  Start-Sleep 30
  $consola = Test-Aws ec2 get-console-output --instance-id $id --latest --query Output
  if ($consola -match 'NAWIA_LISTO') { $listo = $consola; break }
  if ($consola -match 'NAWIA_ERROR') { break }
  Write-Host -NoNewline '.'
}
Write-Host ''
if ($listo) {
  ($listo -split "`n") | Where-Object { $_ -match 'Link:|Clave de especialista:' } | ForEach-Object { Write-Host $_.Trim() }
} else {
  Write-Warning 'Aun no termina o hubo un error. Revisa el registro:'
}
Write-Host ''
Write-Host "Entrar por SSH:        ssh -i `"$pem`" ubuntu@$ip"
Write-Host 'Link, QR y claves:     sudo nawia-enlaces          (dentro de la instancia)'
Write-Host 'Registro instalacion:  sudo tail -f /var/log/nawia-instalacion.log'
Write-Host "Apagar (no cobra CPU): aws ec2 stop-instances --instance-ids $id --region $Region"
Write-Host "Encender:              aws ec2 start-instances --instance-ids $id --region $Region"
Write-Host 'Borrar todo al final:  .\deploy\aws\eliminar.ps1 -Confirmar'
