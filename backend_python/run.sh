#!/usr/bin/env bash
# ==============================================================================
# Script para ejecutar el backend Python (FastAPI) en Linux / VM
# ==============================================================================

set -e

DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
cd "$DIR"

echo "=================================================="
echo "  Iniciando APInyc Backend (Python + FastAPI)    "
echo "=================================================="

if [ ! -d "venv" ]; then
    echo "[INFO] Creando entorno virtual e instalando dependencias..."
    python3 -m venv venv
    ./venv/bin/pip install --upgrade pip
    ./venv/bin/pip install -r requirements.txt
fi

echo "[INFO] Servidor FastAPI iniciando en http://localhost:3000"
echo "[INFO] Documentación Swagger: http://localhost:3000/docs"
echo "[INFO] Endpoint de salud:     http://localhost:3000/health"
echo "=================================================="

./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 3000 --reload --no-proxy-headers
