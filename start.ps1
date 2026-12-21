# TRMS Development Environment

Set-Location -LiteralPath $PSScriptRoot

Write-Host "Starting TRMS environment..." -ForegroundColor Cyan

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

# Verify Django configuration
python manage.py check

if ($LASTEXITCODE -ne 0) {
    Write-Host "Configuration check failed." -ForegroundColor Red
    return
}

Write-Host "TRMS environment ready." -ForegroundColor Green