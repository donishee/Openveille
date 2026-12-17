@echo off
chcp 65001 >nul
title OpenVeille SDAT — Serveur de Veille Stratégique
cd /d "%~dp0\.."

if not exist ".venv\Scripts\uvicorn.exe" (
    echo [ERREUR] Environnement .venv introuvable.
    echo Lancez d'abord : powershell -ExecutionPolicy Bypass -File .\scripts\install_windows.ps1
    pause
    exit /b 1
)

if "%OPENVEILLE_PORT%"=="" set OPENVEILLE_PORT=8080
if "%OPENVEILLE_HOST%"=="" set OPENVEILLE_HOST=0.0.0.0

echo ====================================================================
echo   OPENVEILLE V6.1+ — Cellule de Veille SDAT (Mode Tour Windows LAN)
echo ====================================================================
echo.
echo   Acces local sur cette tour : http://127.0.0.1:%OPENVEILLE_PORT%
echo   Adresses reseau local (LAN) pour les postes collegues :
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /R /C:"IPv4"') do (
    echo     -^> http://%%a:%OPENVEILLE_PORT%
)
echo.
echo   Laissez cette fenetre ouverte pendant l'exploitation.
echo   Appuyez sur Ctrl+C pour arreter proprement OpenVeille.
echo ====================================================================
echo.

".venv\Scripts\uvicorn.exe" app.main:app --host %OPENVEILLE_HOST% --port %OPENVEILLE_PORT%
pause
