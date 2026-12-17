# ==============================================================================
# OpenVeille V6.1+ (SDAT) — Script d'installation automatique pour tour Windows
# Exécuter dans PowerShell après `git clone` depuis GitHub :
#   powershell -ExecutionPolicy Bypass -File .\scripts\install_windows.ps1
# ==============================================================================

$ErrorActionPreference = "Stop"

Write-Host "=== Installation d'OpenVeille SDAT (Tour Windows CPU) ===" -ForegroundColor Cyan

# 1. Vérifier Python 3.12+
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    Write-Host "[ERREUR] Python 3.12+ introuvable. Installez Python 3.12 depuis https://www.python.org/downloads/windows/ (cocher 'Add Python to PATH')." -ForegroundColor Red
    exit 1
}
$pyVer = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
Write-Host "[OK] Python détecté : $pyVer" -ForegroundColor Green

# 2. Créer l'environnement virtuel .venv
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "[..] Création de l'environnement virtuel .venv..." -ForegroundColor Yellow
    & python -m venv .venv
}

Write-Host "[..] Mise à jour de pip et installation des dépendances Python..." -ForegroundColor Yellow
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\pip.exe install -r requirements.txt

# 3. Compiler l'interface React (frontend/dist) si Node.js est présent
$npmCmd = Get-Command npm -ErrorAction SilentlyContinue
if ($npmCmd) {
    Write-Host "[..] Compilation de l'interface web React (frontend/dist)..." -ForegroundColor Yellow
    Push-Location frontend
    & npm ci
    & npm run build
    Pop-Location
    Write-Host "[OK] Interface frontend/dist compilée." -ForegroundColor Green
} else {
    Write-Host "[INFO] Node.js/npm non détecté. Installez Node.js 20+ LTS (https://nodejs.org) puis exécutez 'cd frontend && npm ci && npm run build'." -ForegroundColor Yellow
}

# 4. Créer les dossiers de données et le fichier .env
New-Item -ItemType Directory -Force -Path "data\media", "data\bulletins", "backups" | Out-Null

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[OK] Fichier .env créé à partir de .env.example." -ForegroundColor Green
    Write-Host "[ACTION REQUISE] Ouvrez .env et renseignez :" -ForegroundColor Yellow
    Write-Host "  - SDAT_CHIEF_PIN=<votre_code_PIN_Chef> (protège la validation Chef de Service sans écran de login)" -ForegroundColor Yellow
    Write-Host "  - APP_BASE_URL=http://<IP_LOCALE_DE_CETTE_TOUR>:8080 (pour les liens Telegram/Email)" -ForegroundColor Yellow
} else {
    Write-Host "[OK] Fichier .env déjà présent (conservé)." -ForegroundColor Green
}

Write-Host ""
Write-Host "=== Installation terminée ===" -ForegroundColor Green
Write-Host "Pour démarrer OpenVeille, double-cliquez sur scripts\start_windows.bat" -ForegroundColor Cyan
Write-Host "Astuce réseau local (LAN) : si les postes collègues ne joignent pas le port 8080," -ForegroundColor Gray
Write-Host "ouvrez le port TCP 8080 dans le Pare-feu Windows (profil Réseau Privé uniquement) :" -ForegroundColor Gray
Write-Host "  New-NetFirewallRule -DisplayName 'OpenVeille SDAT 8080' -Direction Inbound -Protocol TCP -LocalPort 8080 -Profile Private -Action Allow" -ForegroundColor Gray
