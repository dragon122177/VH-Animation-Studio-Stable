param([ValidateSet('Auto','Full','Core')][string]$Mode='Auto')
$ErrorActionPreference='Stop'
$root=$PSScriptRoot
Set-Location -LiteralPath $root
$env:PYTHONNOUSERSITE='1'
$env:PYTHONPATH=Join-Path $root 'src'
$env:U2NET_HOME=Join-Path $root 'models\rembg'
$env:PIP_DISABLE_PIP_VERSION_CHECK='1'
$env:PIP_CACHE_DIR=Join-Path $root '.vh_runtime\pip-cache'
$env:PYTHONIOENCODING='utf-8'
$rt=Join-Path $root '.vh_runtime'
$venv=Join-Path $root '.venv'
$vp=Join-Path $venv 'Scripts\python.exe'
$localPython=Join-Path $rt 'python\tools\python.exe'
$portable=Test-Path -LiteralPath (Join-Path $root 'VH-PORTABLE')
$lock=$null
function Invoke-Checked([string]$Exe,[string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Exe $($Arguments -join ' ')" }
}
function Test-Python([string]$Exe,[string]$Code) {
    if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { return $false }
    $ErrorActionPreference='Continue'
    try {
        $output = & $Exe -c $Code 2>&1
        $codeResult = $LASTEXITCODE
        if ($codeResult -eq 0) { return $true }
        Write-Host "Python check failed ($codeResult): $Exe"
        $output | ForEach-Object { Write-Host $_ }
        return $false
    } catch {
        Write-Host ('Python check failed: '+$_.Exception.Message)
        return $false
    }
}
function Get-LocalPython {
    if (Test-Python $localPython 'import sys,venv; assert sys.version_info[:2]==(3,13)') { return $localPython }
    $version='3.13.15'
    $url="https://api.nuget.org/v3-flatcontainer/python/$version/python.$version.nupkg"
    Write-Host "Preparing local CPython $version (no system installation)..."
    $stage=Join-Path $rt ('python-stage-'+[guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
        $leaf=Invoke-RestMethod -Uri "https://api.nuget.org/v3/registration5-semver1/python/$version.json" -TimeoutSec 60
        if ($leaf.catalogEntry -notlike 'https://api.nuget.org/v3/catalog*/data/*') { throw 'Unexpected NuGet catalog URL' }
        $meta=Invoke-RestMethod -Uri $leaf.catalogEntry -TimeoutSec 60
        if ($meta.id -ine 'python' -or $meta.version -ne $version -or $meta.packageHashAlgorithm -ne 'SHA512') { throw 'Invalid runtime metadata' }
        $zip=Join-Path $stage 'python.zip'
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip -TimeoutSec 300
        $hex=(Get-FileHash -LiteralPath $zip -Algorithm SHA512).Hash
        $expected=([BitConverter]::ToString([Convert]::FromBase64String($meta.packageHash))).Replace('-','')
        if ($hex -ne $expected -or (Get-Item -LiteralPath $zip).Length -ne $meta.packageSize) { throw 'Python package verification failed' }
        Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $stage 'package')
        $candidate=Join-Path $stage 'package\tools\python.exe'
        if (-not (Test-Python $candidate 'import sys,venv; assert sys.version_info[:2]==(3,13)')) { throw 'Local Python cannot start' }
        $destination=Join-Path $rt 'python'
        if (Test-Path -LiteralPath $destination) { Move-Item -LiteralPath $destination -Destination ($destination+'.previous-'+[guid]::NewGuid().ToString('N')) }
        Move-Item -LiteralPath (Join-Path $stage 'package') -Destination $destination
        return $localPython
    } finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
}
try {
    if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'VH automatic setup currently targets Windows x64.' }
    New-Item -ItemType Directory -Force -Path $rt | Out-Null
    $lock=[IO.File]::Open((Join-Path $rt 'setup.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    $probe='import sys; assert (3,10)<=sys.version_info[:2]<(3,15) and sys.maxsize>2**32'
    $valid=Test-Python $vp $probe
    if ($portable -and (Test-Path -LiteralPath $localPython)) {
        # Rebind a moved venv to its local interpreter without deleting its installed packages.
        $homeLine=Get-Content -LiteralPath (Join-Path $venv 'pyvenv.cfg') -ErrorAction SilentlyContinue | Where-Object { $_ -match '^home\s*=' } | Select-Object -First 1
        $expectedHome=Split-Path -Parent $localPython
        if ((Test-Path -LiteralPath $venv) -and ($homeLine -notmatch ('^home\s*=\s*'+[regex]::Escape($expectedHome)+'\s*$'))) {
            Write-Host 'Rebinding the moved environment...'
            $cfg=Join-Path $venv 'pyvenv.cfg'
            if (Test-Path -LiteralPath $cfg) {
                $versionLine=Get-Content -LiteralPath $cfg | Where-Object { $_ -match '^version\s*=\s*3\.13\.' }
                if ($versionLine) { Invoke-Checked $localPython @('-m','venv','--upgrade',$venv); $valid=Test-Python $vp $probe }
                else { $valid=$false }
            } else { $valid=$false }
        }
    }
    if (-not $valid) {
        $base=Get-LocalPython
        $previous=$null
        if (Test-Path -LiteralPath $venv) {
            $previous=$venv+'.previous-'+[guid]::NewGuid().ToString('N')
            Move-Item -LiteralPath $venv -Destination $previous
        }
        try { Invoke-Checked $base @('-m','venv',$venv); if (-not (Test-Python $vp $probe)) { throw 'Environment creation failed' } }
        catch {
            if (Test-Path -LiteralPath $venv) { Move-Item -LiteralPath $venv -Destination ($venv+'.failed-'+[guid]::NewGuid().ToString('N')) }
            if ($previous) { Move-Item -LiteralPath $previous -Destination $venv }
            throw
        }
    }
    Invoke-Checked $vp @('-m','vh_engine.bootstrap.setup',$Mode)
    Write-Host 'VH is ready.'
    exit 0
} catch {
    Write-Host ('VH setup stopped: '+$_.Exception.Message) -ForegroundColor Red
    Write-Host 'No game files or models were deleted. Retry VH.bat or run VH-Core.bat for the basic profile.'
    exit 1
} finally { if ($lock) { $lock.Dispose() } }
