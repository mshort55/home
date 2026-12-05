$ErrorActionPreference = 'Stop'
try {
    # Supplied by the controller's protected manifest, independent of guest-local files.
    $allocation = $ExpectedAllocation
    if (-not (Test-Path 'C:\Windows\Setup\Scripts\bootstrap.complete')) { throw 'Bootstrap incomplete' }
    $state = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Setup\State'
    $setup = Get-ItemProperty 'HKLM:\SYSTEM\Setup'
    if ($state.ImageState -ne 'IMAGE_STATE_COMPLETE' -or $setup.OOBEInProgress -ne 0 -or $setup.SystemSetupInProgress -ne 0) { throw 'Windows setup incomplete' }
    $os = Get-CimInstance Win32_OperatingSystem
    if ([int]$os.BuildNumber -lt 22000 -or $os.Caption -notlike '*Windows 11 Pro*') { throw 'Expected Windows 11 Pro' }
    $user = Get-LocalUser -Name $allocation.username
    if (-not $user.Enabled -or $user.PrincipalSource -ne 'Local') { throw 'Expected an enabled local account' }
    $administrators = Get-LocalGroup -SID 'S-1-5-32-544'
    if (-not (Get-LocalGroupMember -Group $administrators | Where-Object { $_.SID -eq $user.SID })) { throw 'Local account is not an administrator' }
    if ($env:COMPUTERNAME -ine $allocation.name) { throw 'Computer name differs' }
    if (-not (Confirm-SecureBootUEFI) -or -not (Get-Tpm).TpmPresent) { throw 'Secure Boot or TPM missing' }
    $ip, $prefix = $allocation.address.Split('/')
    $adapter = Get-NetAdapter | Where-Object MacAddress -eq $allocation.mac.Replace(':', '-')
    if (@($adapter).Count -ne 1 -or -not (Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $ip -and $_.PrefixLength -eq [int]$prefix })) { throw 'Guest address differs' }
    Write-Output 'WINDOWS_LOCAL_ACCOUNT_READY'
    exit 0
} catch {
    Write-Output $_.Exception.Message
    exit 1
}
