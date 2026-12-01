<#
Apaga (detiene) la instancia NawIA. No la borra: el disco, los analisis, la IP y las claves se conservan.
Apagada no cobra CPU/GPU; sigue cobrando el disco y la IP (centavos por dia).
  .\deploy\aws\apagar.ps1
#>
param([string]$Region = 'us-east-2')
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$id = & aws --region $Region --output text ec2 describe-instances --filters "Name=tag:Proyecto,Values=nawia" "Name=instance-state-name,Values=pending,running" --query 'Reservations[].Instances[].InstanceId'
if ($LASTEXITCODE -ne 0) { throw 'No se pudo consultar AWS.' }
if (-not $id) { Write-Host "No hay instancia NawIA encendida en $Region."; return }
& aws --region $Region ec2 stop-instances --instance-ids $id | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'No se pudo apagar.' }
Write-Host "Apagando $id. Para volver a usarla: .\deploy\aws\encender.ps1"
