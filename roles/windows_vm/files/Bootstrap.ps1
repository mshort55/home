$ErrorActionPreference = 'Stop'
Start-Transcript -Path "$PSScriptRoot\bootstrap.log" -Append | Out-Null
try {
    $allocation = Get-Content "$PSScriptRoot\allocation.json" -Raw | ConvertFrom-Json
    foreach ($driver in @('NetKVM\netkvm.inf', 'vioserial\vioser.inf')) {
        & pnputil.exe /add-driver "$PSScriptRoot\Drivers\$driver" /install
        # 259 also means an equal/newer driver is already installed. Device readiness
        # is checked below and independently through the controller's guest-agent probe.
        if ($LASTEXITCODE -notin @(0, 259, 3010)) { throw "VirtIO driver installation failed: $driver, exit $LASTEXITCODE" }
    }
    $mac = $allocation.mac.Replace(':', '-')
    $adapter = $null
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $adapter = Get-NetAdapter | Where-Object MacAddress -eq $mac
        if ($adapter) { break }
        Start-Sleep -Seconds 2
    }
    if (@($adapter).Count -ne 1) { throw 'Expected exactly one allocated VirtIO adapter' }
    $address, $prefix = $allocation.address.Split('/')
    # NetTCPIP cannot reliably disable DHCP on a disconnected adapter. EnableStatic
    # configures persistent IPv4 settings atomically while the virtual cable is out.
    $configuration = Get-CimInstance Win32_NetworkAdapterConfiguration -Filter "InterfaceIndex=$($adapter.ifIndex)"
    if (@($configuration).Count -ne 1) { throw 'Missing allocated adapter configuration' }
    $existing = Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -eq $address -and $_.PrefixLength -eq [int]$prefix }
    if (-not $existing) {
        $bits = ('1' * [int]$prefix).PadRight(32, '0')
        $mask = (0..3 | ForEach-Object { [Convert]::ToInt32($bits.Substring($_ * 8, 8), 2) }) -join '.'
        $result = Invoke-CimMethod -InputObject $configuration -MethodName EnableStatic -Arguments @{IPAddress=[string[]]@($address); SubnetMask=[string[]]@($mask)}
        if ($result.ReturnValue -notin @(0, 1)) { throw "Static address configuration failed: $($result.ReturnValue)" }
    }
    $result = Invoke-CimMethod -InputObject $configuration -MethodName SetGateways -Arguments @{DefaultIPGateway=[string[]]@($allocation.gateway)}
    if ($result.ReturnValue -notin @(0, 1)) { throw "Gateway configuration failed: $($result.ReturnValue)" }
    Set-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -ServerAddresses $allocation.dns
    if (-not (Get-Service QEMU-GA -ErrorAction SilentlyContinue)) {
        $install = Start-Process msiexec.exe -ArgumentList @('/i', "$PSScriptRoot\qemu-ga-x86_64.msi", '/qn', '/norestart', '/l*v', "$PSScriptRoot\qemu-agent-install.log") -Wait -PassThru
        if ($install.ExitCode -notin @(0, 3010)) { throw "QEMU guest agent installation failed: exit $($install.ExitCode)" }
    }
    Set-Service QEMU-GA -StartupType Automatic
    Start-Service QEMU-GA
    # The completion probe also waits for OOBE and independently checks the local account.
    New-Item -ItemType File "$PSScriptRoot\bootstrap.complete" -Force | Out-Null
    exit 0
} catch {
    Write-Error $_ -ErrorAction Continue
    exit 1
} finally {
    Stop-Transcript | Out-Null
}
