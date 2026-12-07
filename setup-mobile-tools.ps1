# AgnoGuard: download the Android testing tools (JDK 17, Maestro, Android SDK, emulator) when missing.
# Settings come from backend\.env, then backend\.env.example. Tools already installed are not downloaded again.
# The paths of what it installs are written back to backend\.env.
#   .\setup-mobile-tools.ps1              install what is missing (asks first, unless AGNOGUARD_MOBILE_AUTO_INSTALL=yes)
#   .\setup-mobile-tools.ps1 -CheckOnly   only report what is found and what is missing
# Exit code 0 = nothing left to do (or skipped), 1 = something is still missing.
# Keep this file ASCII: Windows PowerShell 5.1 misreads UTF-8 without a BOM.
param(
    [switch]$CheckOnly,
    [string]$EnvFile = (Join-Path $PSScriptRoot "backend\.env")
)
$ErrorActionPreference = "Continue"  # native commands report through exit codes
$backendDir = Join-Path $PSScriptRoot "backend"
$exampleFile = Join-Path $backendDir ".env.example"
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Read-EnvValue($file, $key) {
    if (-not (Test-Path $file)) { return $null }
    $line = [IO.File]::ReadAllLines($file, $utf8) | Where-Object { $_ -match "^\s*$key\s*=" } | Select-Object -Last 1
    if ($null -eq $line) { return $null }
    return ($line -split '=', 2)[1].Trim().Trim('"')
}

function Get-Setting($key) {
    $value = Read-EnvValue $EnvFile $key
    if (-not $value) { $value = Read-EnvValue $exampleFile $key }
    return $value
}

function Save-Setting($key, $value) {
    $lines = New-Object System.Collections.Generic.List[string]
    if (Test-Path $EnvFile) { $lines.AddRange([IO.File]::ReadAllLines($EnvFile, $utf8)) }
    $index = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "^\s*$key\s*=") { $index = $i } }
    if ($index -lt 0) {
        for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "^\s*#\s*$key\s*=\s*$") { $index = $i } }
    }
    if ($index -ge 0) { $lines[$index] = "$key=$value" } else { $lines.Add("$key=$value") }
    [IO.File]::WriteAllLines($EnvFile, $lines, $utf8)
}

function Test-CanAsk { return [Environment]::UserInteractive -and -not [Console]::IsInputRedirected }

# Google's tool installs without asking, so the acceptance is asked for here, before anything of Android's is downloaded.
function Confirm-AndroidTerms {
    if ("$(Get-Setting 'AGNOGUARD_ANDROID_ACCEPT_TERMS')".ToLower() -eq "yes") { return $true }
    Write-Host "`nThe Android SDK and emulator come under Google's terms. Read them first:" -ForegroundColor Yellow
    Write-Host "  $(Get-Setting 'AGNOGUARD_ANDROID_TERMS_URL')"
    Write-Host "Google's command-line tool also collects usage data."
    if (-not (Test-CanAsk)) { return $false }
    return (Read-Host "Type accept to agree and download, or press Enter to skip Android") -eq "accept"
}

function Find-First($candidates) {
    foreach ($c in $candidates) { if ($c -and (Test-Path $c)) { return $c } }
    return $null
}

# -- Where things are now (the same places the backend looks) ----------------
function Find-JavaHome {
    $homes = @((Get-Setting "AGNOGUARD_JAVA_HOME"), $env:JAVA_HOME)
    $homes += Get-ChildItem "$env:ProgramFiles\Microsoft" -Directory -Filter "jdk-17*" -ErrorAction SilentlyContinue | ForEach-Object FullName
    foreach ($h in $homes) {
        if (-not $h) { continue }
        $release = Join-Path $h "release"
        if ((Test-Path (Join-Path $h "bin\java.exe")) -and (Test-Path $release) -and (Select-String -Path $release -Pattern '^JAVA_VERSION="17\.' -Quiet)) { return $h }
    }
    return $null
}

function Find-Maestro {
    $found = Find-First @((Get-Setting "AGNOGUARD_MAESTRO_PATH"), (Join-Path $HOME ".maestro\bin\maestro.bat"))
    if ($found) { return $found }
    $command = Get-Command maestro -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    return $null
}

function Find-Sdk {
    $roots = @((Get-Setting "AGNOGUARD_ANDROID_SDK_DIR"), $env:ANDROID_HOME, $env:ANDROID_SDK_ROOT)
    if ($env:LOCALAPPDATA) { $roots += Join-Path $env:LOCALAPPDATA "Android\Sdk" }
    foreach ($r in $roots) { if ($r -and (Test-Path (Join-Path $r "platform-tools\adb.exe"))) { return $r } }
    return $null
}

function Get-MissingPackages($sdk, $packages) {
    return @($packages | Where-Object { -not $sdk -or -not (Test-Path (Join-Path $sdk ($_ -replace ';', '\'))) })
}

function Find-Avd($name) {
    $folders = @((Get-Setting "AGNOGUARD_ANDROID_AVD_HOME"), $env:ANDROID_AVD_HOME, (Join-Path $HOME ".android\avd"))
    foreach ($f in $folders) { if ($f -and (Test-Path (Join-Path $f "$name.ini"))) { return $f } }
    return $null
}

# -- Downloading --------------------------------------------------------------
# Downloads a ZIP and unpacks it into a new folder; returns that folder. A half download is never used.
function Expand-Download($url, $label) {
    if (-not $url) { throw "No download address for $label. Set it in backend\.env (see backend\.env.example)." }
    $work = Join-Path $toolsDir ("_download\" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force $work -ErrorAction Stop | Out-Null
    $zip = Join-Path $work "package.zip"
    Write-Host "Downloading $label..." -ForegroundColor Cyan
    & "$env:SystemRoot\System32\curl.exe" --fail --location --retry 3 --progress-bar --output $zip $url
    if ($LASTEXITCODE -ne 0) { throw "Could not download $label from $url" }
    $out = Join-Path $work "unpacked"
    New-Item -ItemType Directory -Force $out -ErrorAction Stop | Out-Null
    Write-Host "Unpacking $label..." -ForegroundColor Cyan
    & "$env:SystemRoot\System32\tar.exe" -xf $zip -C $out
    if ($LASTEXITCODE -ne 0) { throw "Could not unpack $label" }
    return $out
}

function Move-Into($source, $target) {
    if (Test-Path $target) { throw "$target already exists but is incomplete. Delete it and run this again." }
    New-Item -ItemType Directory -Force (Split-Path $target) -ErrorAction Stop | Out-Null
    Move-Item $source $target -ErrorAction Stop
}

# -- What is missing? ---------------------------------------------------------
$mode = "$(Get-Setting 'AGNOGUARD_MOBILE_AUTO_INSTALL')".ToLower()
if ($mode -eq "no" -and -not $CheckOnly) { exit 0 }

$packages = @("$(Get-Setting 'AGNOGUARD_ANDROID_PACKAGES')" -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$systemImage = $packages | Where-Object { $_ -like "system-images;*" } | Select-Object -First 1
$avdName = Get-Setting "AGNOGUARD_ANDROID_AVD_NAME"
if (-not $avdName) { $avdName = "agnoguard-sandbox" }  # the backend's default

$javaHome = Find-JavaHome
$maestro = Find-Maestro
$sdk = Find-Sdk
$missingPackages = @(Get-MissingPackages $sdk $packages)
$avdHome = Find-Avd $avdName

$missing = @()
if (-not $javaHome) { $missing += "JDK 17" }
if (-not $maestro) { $missing += "Maestro" }
if (-not $sdk) { $missing += "Android SDK" }
if ($missingPackages.Count) { $missing += "Android packages: $($missingPackages -join ', ')" }
if (-not $avdHome) { $missing += "emulator device '$avdName'" }

if ($CheckOnly) {
    Write-Host "JDK 17:          $(if ($javaHome) { $javaHome } else { 'missing' })"
    Write-Host "Maestro:         $(if ($maestro) { $maestro } else { 'missing' })"
    Write-Host "Android SDK:     $(if ($sdk) { $sdk } else { 'missing' })"
    Write-Host "SDK packages:    $(if ($missingPackages.Count) { 'missing ' + ($missingPackages -join ', ') } else { 'all present' })"
    Write-Host "Emulator device: $(if ($avdHome) { "$avdName in $avdHome" } else { 'missing' })"
}
if (-not $missing.Count) {
    if (-not $CheckOnly) { Write-Host "Android testing tools: ready." -ForegroundColor Green }
    exit 0
}
if ($CheckOnly) { exit 1 }

$toolsDir = Get-Setting "AGNOGUARD_MOBILE_TOOLS_DIR"
if (-not $toolsDir) {
    $dataDir = Get-Setting "AGNOGUARD_DATA_DIR"
    if (-not $dataDir) { $dataDir = "data" }
    if (-not [IO.Path]::IsPathRooted($dataDir)) { $dataDir = Join-Path $backendDir $dataDir }
    $toolsDir = Join-Path $dataDir "tools"
}
$toolsDir = [IO.Path]::GetFullPath($toolsDir)
$minFreeGb = 0
[void][double]::TryParse("$(Get-Setting 'AGNOGUARD_MOBILE_INSTALL_MIN_FREE_GB')", [ref]$minFreeGb)

Write-Host "`nAndroid app testing needs tools that are not on this computer:" -ForegroundColor Yellow
$missing | ForEach-Object { Write-Host "  - $_" }
Write-Host "They go in $toolsDir (several GB). Web and API testing work without them."

if ($mode -ne "yes") {
    if (-not (Test-CanAsk)) {
        Write-Host "No one to ask, so nothing was downloaded. Run .\setup-mobile-tools.ps1 in a terminal." -ForegroundColor Yellow
        exit 1
    }
    $answer = Read-Host "Download now? [y = yes, n = not now, never = don't ask again]"
    if ($answer -eq "never") { Save-Setting "AGNOGUARD_MOBILE_AUTO_INSTALL" "no"; exit 0 }
    if ($answer -notmatch '^(y|yes)$') { exit 0 }
}

try {
    if ($toolsDir -match '\s') { throw "The tools folder path contains a space, which Android's tools do not accept. Set AGNOGUARD_MOBILE_TOOLS_DIR to a path without spaces." }
    New-Item -ItemType Directory -Force $toolsDir -ErrorAction Stop | Out-Null
    $drive = New-Object IO.DriveInfo([IO.Path]::GetPathRoot($toolsDir))
    if ($minFreeGb -gt 0 -and ($drive.AvailableFreeSpace / 1GB) -lt $minFreeGb) {
        throw ("Not enough space on {0}: {1:N1} GB free, {2} GB needed. Set AGNOGUARD_MOBILE_TOOLS_DIR to another drive." -f $drive.Name, ($drive.AvailableFreeSpace / 1GB), $minFreeGb)
    }

    if (-not $javaHome) {
        $out = Expand-Download (Get-Setting "AGNOGUARD_JDK_DOWNLOAD_URL") "JDK 17"
        $inner = Get-ChildItem $out -Directory | Select-Object -First 1
        $javaHome = Join-Path $toolsDir "jdk17"
        Move-Into $inner.FullName $javaHome
        Save-Setting "AGNOGUARD_JAVA_HOME" $javaHome
    }

    if (-not $maestro) {
        $out = Expand-Download (Get-Setting "AGNOGUARD_MAESTRO_DOWNLOAD_URL") "Maestro"
        $inner = Get-ChildItem $out -Directory | Select-Object -First 1
        Move-Into $inner.FullName (Join-Path $toolsDir "maestro")
        $maestro = Join-Path $toolsDir "maestro\bin\maestro.bat"
        if (-not (Test-Path $maestro)) { throw "The Maestro download did not contain bin\maestro.bat" }
        Save-Setting "AGNOGUARD_MAESTRO_PATH" $maestro
    }

    if (-not $sdk -or $missingPackages.Count -or -not $avdHome) {
        if ((-not $sdk -or $missingPackages.Count) -and -not (Confirm-AndroidTerms)) {
            throw "Google's Android terms were not accepted, so the Android SDK and emulator were not downloaded."
        }
        $env:JAVA_HOME = $javaHome
        if (-not $sdk) { $sdk = Join-Path $toolsDir "android-sdk" }
        $cmdline = Join-Path $sdk "cmdline-tools\latest"
        if (-not (Test-Path (Join-Path $cmdline "bin\sdkmanager.bat"))) {
            $out = Expand-Download (Get-Setting "AGNOGUARD_ANDROID_CMDLINE_TOOLS_URL") "Android command-line tools"
            Move-Into (Join-Path $out "cmdline-tools") $cmdline
        }
        $sdkmanager = Join-Path $cmdline "bin\sdkmanager.bat"

        $missingPackages = @(Get-MissingPackages $sdk $packages)
        if ($missingPackages.Count) {
            # Quoted, because cmd.exe would split a package name at ';'
            $quoted = $missingPackages | ForEach-Object { "`"$_`"" }
            & $sdkmanager "--sdk_root=$sdk" @quoted
            $stillMissing = @(Get-MissingPackages $sdk $packages)
            if ($stillMissing.Count) { throw "Not installed (see the messages above): $($stillMissing -join ', ')" }
        }
        Save-Setting "AGNOGUARD_ANDROID_SDK_DIR" $sdk

        if (-not $avdHome) {
            if (-not $systemImage) { throw "AGNOGUARD_ANDROID_PACKAGES has no system-images entry, so no emulator device can be made." }
            $avdHome = Get-Setting "AGNOGUARD_ANDROID_AVD_HOME"
            if (-not $avdHome) { $avdHome = Join-Path $toolsDir "avd" }
            New-Item -ItemType Directory -Force $avdHome -ErrorAction Stop | Out-Null
            $env:ANDROID_AVD_HOME = $avdHome
            $env:ANDROID_HOME = $sdk
            $env:ANDROID_SDK_ROOT = $sdk
            $device = Get-Setting "AGNOGUARD_ANDROID_AVD_DEVICE"
            $avdArgs = @("create", "avd", "--name", $avdName, "--package", "`"$systemImage`"")
            if ($device) { $avdArgs += @("--device", $device) }
            "no" | & (Join-Path $cmdline "bin\avdmanager.bat") @avdArgs  # "no": no custom hardware profile
            if (-not (Test-Path (Join-Path $avdHome "$avdName.ini"))) { throw "The emulator device '$avdName' was not created." }
            Save-Setting "AGNOGUARD_ANDROID_AVD_HOME" $avdHome
        }

        $emulator = Join-Path $sdk "emulator\emulator.exe"
        if (Test-Path $emulator) {
            & $emulator -accel-check
            if ($LASTEXITCODE -ne 0) { Write-Warning "The emulator has no hardware acceleration. Turn on virtualization (BIOS) and 'Windows Hypervisor Platform'." }
        }
    }
    Write-Host "Android testing tools: installed. Paths saved to $EnvFile." -ForegroundColor Green
    $result = 0
} catch {
    Write-Host "Android testing tools were not fully installed: $($_.Exception.Message)" -ForegroundColor Red
    $result = 1
}
Remove-Item (Join-Path $toolsDir "_download") -Recurse -Force -ErrorAction SilentlyContinue
exit $result
