# Run in Windows PowerShell 5.1. All device operations are mocked in child processes.
param([string]$BootstrapPath = "$PSScriptRoot\..\roles\windows_vm\files\Bootstrap.ps1")
$ErrorActionPreference = 'Stop'
$root = Join-Path ([IO.Path]::GetTempPath()) ('home-bootstrap-test-' + [guid]::NewGuid())
New-Item -ItemType Directory $root | Out-Null
$cases = @(
    @{ Name='fresh'; DriverCode=0; MsiCode=0; Existing=$false; Adapter=$true; Expected=0 },
    @{ Name='current-driver'; DriverCode=259; MsiCode=0; Existing=$false; Adapter=$true; Expected=0 },
    @{ Name='reboot-driver'; DriverCode=3010; MsiCode=3010; Existing=$false; Adapter=$true; Expected=0 },
    @{ Name='driver-error'; DriverCode=5; MsiCode=0; Existing=$false; Adapter=$true; Expected=1 },
    @{ Name='missing-device'; DriverCode=259; MsiCode=0; Existing=$false; Adapter=$false; Expected=1 },
    @{ Name='msi-error'; DriverCode=0; MsiCode=1603; Existing=$false; Adapter=$true; Expected=1 },
    @{ Name='address-error'; DriverCode=0; MsiCode=0; Existing=$false; Adapter=$true; NetworkError='EnableStatic'; Expected=1 },
    @{ Name='gateway-error'; DriverCode=0; MsiCode=0; Existing=$false; Adapter=$true; NetworkError='SetGateways'; Expected=1 },
    @{ Name='repeat'; DriverCode=259; MsiCode=0; Existing=$true; Adapter=$true; Expected=0 }
)
$mock = @'
$case = Get-Content "$PSScriptRoot\case.json" -Raw | ConvertFrom-Json
function pnputil.exe { $global:LASTEXITCODE = $case.DriverCode }
function Start-Transcript { }
function Stop-Transcript { }
function Start-Sleep { }
function Get-NetAdapter {
    if ($case.Adapter) { [pscustomobject]@{MacAddress='02-77-00-00-C9-00';ifIndex=6} }
}
function Get-NetIPAddress {
    if ($case.Existing) { [pscustomobject]@{IPAddress='10.77.30.20';PrefixLength=24} }
}
function Get-CimInstance { [pscustomobject]@{InterfaceIndex=6} }
function Invoke-CimMethod {
    param($InputObject,$MethodName,$Arguments)
    if ($case.Existing -and $MethodName -eq 'EnableStatic') { throw 'Repeat must reuse the existing address' }
    if ($MethodName -eq 'EnableStatic' -and ($Arguments.IPAddress[0] -ne '10.77.30.20' -or $Arguments.SubnetMask[0] -ne '255.255.255.0')) { throw 'Incorrect static network arguments' }
    if ($MethodName -eq 'SetGateways' -and $Arguments.DefaultIPGateway[0] -ne '10.77.30.254') { throw 'Incorrect gateway' }
    if ($case.NetworkError -eq $MethodName) { return [pscustomobject]@{ReturnValue=91} }
    [pscustomobject]@{ReturnValue=0}
}
function Set-DnsClientServerAddress { }
function Get-Service { if ($case.Existing) { [pscustomobject]@{Status='Running'} } }
function Start-Process {
    if ($case.Existing) { throw 'Repeat must not reinstall the running guest agent' }
    [pscustomobject]@{ExitCode=$case.MsiCode}
}
function Set-Service { }
function Start-Service { }
& "$PSScriptRoot\Bootstrap.ps1"
exit $LASTEXITCODE
'@
try {
    foreach ($case in $cases) {
        $directory = Join-Path $root $case.Name
        New-Item -ItemType Directory $directory | Out-Null
        Copy-Item $BootstrapPath "$directory\Bootstrap.ps1"
        $case | ConvertTo-Json | Set-Content "$directory\case.json"
        @{mac='02:77:00:00:c9:00';address='10.77.30.20/24';gateway='10.77.30.254';dns='10.77.30.254'} |
            ConvertTo-Json | Set-Content "$directory\allocation.json"
        $mock | Set-Content "$directory\run.ps1"
        $process = Start-Process powershell.exe -ArgumentList @('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',"`"$directory\run.ps1`"") -Wait -PassThru -WindowStyle Hidden -RedirectStandardOutput "$directory\stdout.log" -RedirectStandardError "$directory\stderr.log"
        $complete = Test-Path "$directory\bootstrap.complete"
        if ($process.ExitCode -ne $case.Expected -or $complete -ne ($case.Expected -eq 0)) {
            throw "Bootstrap regression failed: $($case.Name); exit $($process.ExitCode); complete $complete; $(Get-Content "$directory\stderr.log" -Raw)"
        }
        Write-Output "PASS $($case.Name)"
    }
} finally {
    Remove-Item $root -Recurse -Force
}
