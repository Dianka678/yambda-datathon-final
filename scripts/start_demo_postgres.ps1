param(
    [Parameter(Mandatory = $true)][string]$PostgresBin,
    [int]$Port = 55432
)

$ErrorActionPreference = 'Stop'
$demoRoot = Join-Path $PSScriptRoot '../data/postgres-demo'
New-Item -ItemType Directory -Path $demoRoot -Force | Out-Null
$demoRoot = (Resolve-Path -LiteralPath $demoRoot).Path
$cluster = Join-Path $demoRoot 'cluster'
$credential = Join-Path $demoRoot 'admin.dpapi'
$log = Join-Path $demoRoot 'server.log'
$pgCtl = Join-Path $PostgresBin 'pg_ctl.exe'

if (-not (Test-Path -LiteralPath (Join-Path $cluster 'PG_VERSION'))) {
    $secret = [Convert]::ToBase64String([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
    $passwordFile = Join-Path $demoRoot 'init-password.tmp'
    try {
        Set-Content -LiteralPath $passwordFile -Value $secret -Encoding ascii
        & (Join-Path $PostgresBin 'initdb.exe') -D $cluster -U yambda_admin --encoding=UTF8 --locale=C --auth=scram-sha-256 "--pwfile=$passwordFile"
        if ($LASTEXITCODE -ne 0) { throw 'initdb failed' }
        ConvertTo-SecureString $secret -AsPlainText -Force | ConvertFrom-SecureString |
            Set-Content -LiteralPath $credential -Encoding ascii
    }
    finally {
        if (Test-Path -LiteralPath $passwordFile) { Remove-Item -LiteralPath $passwordFile }
    }
}

& $pgCtl status -D $cluster *> $null
if ($LASTEXITCODE -ne 0) {
    & $pgCtl start -D $cluster -l $log -o "-h 127.0.0.1 -p $Port" -w
    if ($LASTEXITCODE -ne 0) { throw 'Could not start the local demo server' }
}

$localSecret = Get-Content -LiteralPath $credential | ConvertTo-SecureString
$previousDemoPassword = $env:PGPASSWORD
try {
    $env:PGPASSWORD = [System.Net.NetworkCredential]::new('', $localSecret).Password
    $clientArgs = @('-h', '127.0.0.1', '-p', $Port, '-U', 'yambda_admin', '-w')
    $exists = & (Join-Path $PostgresBin 'psql.exe') @clientArgs -X -At -d postgres -c "SELECT 1 FROM pg_database WHERE datname = 'yambda_demo'"
    if ($LASTEXITCODE -ne 0) { throw 'Could not connect to the demo server' }
    if ($exists -ne '1') {
        & (Join-Path $PostgresBin 'createdb.exe') @clientArgs yambda_demo
        if ($LASTEXITCODE -ne 0) { throw 'Could not create yambda_demo' }
    }
    Write-Output "yambda_demo is available on 127.0.0.1:$Port"
}
finally {
    $env:PGPASSWORD = $previousDemoPassword
}
