<#
Pone un dominio propio (ej. nawia.xyz) en la instancia NawIA, o vuelve a <ip>.sslip.io.
Antes: en el proveedor del dominio, crear un registro A  @ -> <IP elastica>  (la muestra este script).
  .\deploy\aws\dominio.ps1 -Dominio nawia.xyz
  .\deploy\aws\dominio.ps1 -Quitar
#>
param([string]$Region = 'us-east-2', [string]$Dominio = '', [switch]$Quitar)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$Dominio = $Dominio.Trim().ToLower()
if (-not $Quitar -and $Dominio -notmatch '^[a-z0-9.-]+\.[a-z]{2,}$') { throw 'Indica -Dominio nawia.xyz (minusculas, sin https://) o -Quitar' }
$pem = Join-Path $PSScriptRoot 'nawia-ssh.pem'
if (-not (Test-Path $pem)) { throw "Falta $pem (lo crea desplegar.ps1)." }
$ip = & aws --region $Region --output text ec2 describe-instances --filters "Name=tag:Proyecto,Values=nawia" "Name=instance-state-name,Values=running" --query 'Reservations[0].Instances[0].PublicIpAddress'
if ($LASTEXITCODE -ne 0 -or -not $ip -or $ip -eq 'None') { throw "No hay instancia NawIA encendida en $Region. Enciendela con .\deploy\aws\encender.ps1" }

if (-not $Quitar) {
  # El certificado HTTPS solo sale si el dominio ya apunta a esta IP.
  $resuelto = (Resolve-DnsName $Dominio -Type A -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress }).IPAddress
  if ($resuelto -notcontains $ip) {
    Write-Warning "$Dominio apunta a '$($resuelto -join ', ')' y deberia apuntar a $ip. Crea o corrige el registro A y espera unos minutos."
    return
  }
}
$arg = if ($Quitar) { 'quitar' } else { $Dominio }
& ssh -i $pem -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 "ubuntu@$ip" "sudo nawia-dominio-propio $arg"
if ($LASTEXITCODE -ne 0) { throw 'No se pudo cambiar el dominio (si el servidor es antiguo, primero .\deploy\aws\actualizar.ps1).' }
