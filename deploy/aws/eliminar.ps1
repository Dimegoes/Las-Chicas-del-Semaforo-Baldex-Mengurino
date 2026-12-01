<#
Borra todo lo que creo desplegar.ps1 (etiqueta Proyecto=nawia): instancia y su disco, IP elastica,
grupo de seguridad y par de claves. Los analisis guardados en el servidor se pierden: descarga antes el CSV
o copia la carpeta de resultados (ver LEEME.txt).

  .\deploy\aws\eliminar.ps1                           solo muestra lo que borraria
  .\deploy\aws\eliminar.ps1 -Confirmar                lo borra todo
  .\deploy\aws\eliminar.ps1 -Confirmar -SoloInstancia borra solo la instancia y su disco; conserva la IP elastica,
      el grupo de seguridad y la clave SSH para volver a desplegar (por ejemplo, de CPU a GPU) con la MISMA IP y dominio.
      La IP sin instancia cuesta ~US$ 0,12 por dia.
#>
param([string]$Region = 'us-east-2', [switch]$Confirmar, [switch]$SoloInstancia)
$ErrorActionPreference = 'Stop'
$nombre = 'nawia'
function Invoke-Aws {
  $out = & aws --region $Region --output text @args
  if ($LASTEXITCODE -ne 0) { throw "Fallo: aws $($args -join ' ')" }
  return $out
}

$instancias = @(Invoke-Aws ec2 describe-instances --filters "Name=tag:Proyecto,Values=$nombre" "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId' | ForEach-Object { $_ -split '\s+' } | Where-Object { $_ })
$ips = @(Invoke-Aws ec2 describe-addresses --filters "Name=tag:Proyecto,Values=$nombre" --query 'Addresses[].AllocationId' | ForEach-Object { $_ -split '\s+' } | Where-Object { $_ })
$sg = Invoke-Aws ec2 describe-security-groups --filters "Name=group-name,Values=$nombre" --query 'SecurityGroups[0].GroupId'
$clave = & aws --region $Region --output text ec2 describe-key-pairs --key-names $nombre --query 'KeyPairs[0].KeyPairId' 2>$null

Write-Host "Instancias:         $($instancias -join ', ')"
Write-Host "IP elasticas:       $($ips -join ', ')"
Write-Host "Grupo de seguridad: $sg"
Write-Host "Par de claves:      $clave"
if (-not $Confirmar) { Write-Host "`nNada borrado. Para borrar: .\deploy\aws\eliminar.ps1 -Confirmar"; return }

if ($instancias) {
  Invoke-Aws ec2 terminate-instances --instance-ids @instancias | Out-Null
  Write-Host 'Terminando instancias (1-3 min)...'
  Invoke-Aws ec2 wait instance-terminated --instance-ids @instancias
}
if ($SoloInstancia) {
  Write-Host 'Instancia borrada. Se conservan la IP elastica, el grupo de seguridad y la clave SSH.'
  Write-Host 'Siguiente paso, por ejemplo: .\deploy\aws\desplegar.ps1 -Tipo g4dn.xlarge'
  return
}
foreach ($a in $ips) { Invoke-Aws ec2 release-address --allocation-id $a | Out-Null }
if ($sg -and $sg -ne 'None') { Invoke-Aws ec2 delete-security-group --group-id $sg | Out-Null }
if ($clave) { Invoke-Aws ec2 delete-key-pair --key-name $nombre | Out-Null }
$pem = Join-Path $PSScriptRoot 'nawia-ssh.pem'
if (Test-Path $pem) { Remove-Item $pem -Force }
Write-Host 'Listo: no queda nada de NawIA en AWS que genere costo.'
