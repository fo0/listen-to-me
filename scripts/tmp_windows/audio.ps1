# TEMPORARY (#534): virtual audio cables for the Windows check. VB-CABLE and
# Hi-Fi Cable from their maker's own site; the driver's own certificate is
# trusted first, so that the installer asks nothing.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force out, cable | Out-Null
foreach ($hive in 'HKCU:', 'HKLM:') {
  foreach ($sub in '', '\NonPackaged') {
    $key = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone$sub"
    New-Item -Path $key -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $key -Name Value -Value Allow -ErrorAction SilentlyContinue
  }
}
Get-Service Audiosrv, AudioEndpointBuilder | Format-Table Name, Status, StartType
Set-Service AudioEndpointBuilder -StartupType Automatic
Set-Service Audiosrv -StartupType Automatic
Start-Service AudioEndpointBuilder; Start-Service Audiosrv
Get-Service Audiosrv, AudioEndpointBuilder | Format-Table Name, Status, StartType

function Install-Cable($url, $name, $setup) {
  Invoke-WebRequest $url -OutFile "cable/$name.zip" -UseBasicParsing
  Expand-Archive "cable/$name.zip" "cable/$name" -Force
  Get-ChildItem "cable/$name" -Recurse | Select-Object -ExpandProperty Name | Out-String | Write-Output
  $files = Get-ChildItem "cable/$name" -Recurse -Include *.cat, *.sys, *.exe
  foreach ($f in $files) {
    $sig = Get-AuthenticodeSignature $f.FullName
    if ($sig.SignerCertificate) {
      $cer = "cable/$($sig.SignerCertificate.Thumbprint).cer"
      [IO.File]::WriteAllBytes((Join-Path $PWD $cer), $sig.SignerCertificate.Export('Cert'))
      certutil -f -addstore TrustedPublisher $cer | Select-Object -Last 1
    }
  }
  $exe = Get-ChildItem "cable/$name" -Recurse -Filter $setup | Select-Object -First 1
  $p = Start-Process $exe.FullName -ArgumentList '-i', '-h' -PassThru -Verb RunAs
  if (-not $p.WaitForExit(120000)) { "$name setup still running after 120 s"; }
  else { "$name setup exit code $($p.ExitCode)" }
}
Install-Cable 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip' 'vbcable' 'VBCABLE_Setup_x64.exe'
Install-Cable 'https://download.vb-audio.com/Download_CABLE/HiFiCableAsioBridgeSetup_v1007.zip' 'hificable' '*Setup*.exe'
Start-Sleep 5
Restart-Service Audiosrv -Force
Start-Sleep 3
Get-PnpDevice -Class MEDIA, AudioEndpoint -ErrorAction SilentlyContinue | Format-Table Status, Class, FriendlyName, InstanceId -AutoSize | Out-String -Width 220
Get-Process | Where-Object MainWindowTitle | Format-Table Id, ProcessName, MainWindowTitle
exit 0
