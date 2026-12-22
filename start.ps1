# TRMS Development Environment

Set-Location -LiteralPath $PSScriptRoot

Write-Host "Starting TRMS environment..." -ForegroundColor Cyan

# Validate environment prerequisites
$requiredFiles = @{
    "Virtual environment" = "$PSScriptRoot\.venv\Scripts\Activate.ps1"
    "Python interpreter" = "$PSScriptRoot\.venv\Scripts\python.exe"
    "Environment configuration" = "$PSScriptRoot\.env"
    "MFA encryption key" = "$env:LOCALAPPDATA\TRMS\mfa.key"
}

$missingFiles = @()

foreach ($item in $requiredFiles.GetEnumerator()) {
    if (-not (Test-Path -LiteralPath $item.Value -PathType Leaf)) {
        $missingFiles += $item.Key
    }
}

if ($missingFiles.Count -gt 0) {
    Write-Host "Missing environment prerequisites:" -ForegroundColor Red

    foreach ($item in $missingFiles) {
        Write-Host " - $item" -ForegroundColor Yellow
    }

    Write-Host "Complete environment setup before continuing." `
        -ForegroundColor Red

    return
}

Write-Host "Environment prerequisites verified." -ForegroundColor Green

# Activate Python virtual environment
& "$PSScriptRoot\.venv\Scripts\Activate.ps1"

# Request database credentials
$credential = Get-Credential `
    -UserName "trms_app" `
    -Message "Enter TRMS database password"

if ($null -eq $credential) {
    Write-Host "Login cancelled." -ForegroundColor Yellow
    return
}

$env:DB_PASSWORD = $credential.GetNetworkCredential().Password

# Initialize local document storage directories
$storageRoot = Join-Path $env:LOCALAPPDATA "TRMS\storage"

$directories = @(
    "private",
    "quarantine",
    "temp"
)

foreach ($directory in $directories) {
    $path = Join-Path $storageRoot $directory

    if (-not (Test-Path -LiteralPath $path -PathType Container)) {
        New-Item -ItemType Directory -Path $path `
            -Force -ErrorAction Stop | Out-Null

        Write-Host "Created storage directory: $directory" `
            -ForegroundColor Green
    }
}

# Verify Django configuration
python manage.py check

if ($LASTEXITCODE -ne 0) {
    Write-Host "Configuration check failed." -ForegroundColor Red
    return
}

Write-Host "TRMS environment ready." -ForegroundColor Green