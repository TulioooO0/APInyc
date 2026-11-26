@echo off
REM ==============================================================================
REM Script para ejecutar el backend Python (FastAPI) en Windows
REM ==============================================================================

echo ==================================================
echo   Iniciando APInyc Backend (Python + FastAPI)    
echo ==================================================

cd /d "%~dp0"

IF NOT EXIST "venv\Scripts\python.exe" (
    echo [ERROR] No se encontro el entorno virtual en venv.
    echo Por favor ejecuta: python -m venv venv ^&^& .\venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

echo [INFO] Servidor FastAPI iniciando en http://localhost:3000
echo [INFO] Documentacion Swagger: http://localhost:3000/docs
echo [INFO] Endpoint de salud:     http://localhost:3000/health
echo ==================================================

.\venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 3000 --reload --no-proxy-headers
