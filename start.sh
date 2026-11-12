#!/usr/bin/env bash
# ==============================================================================
# Script de inicio para máquina virtual (Linux) - APInyc PostGIS Gemini
# ==============================================================================

set -e

echo "=================================================="
echo "  Iniciando API PostGIS + Gemini (NYC Dataset)    "
echo "=================================================="

# 1. Verificar archivo .env
if [ ! -f .env ]; then
  echo "[AVISO] No se encontró el archivo .env. Creando a partir de .env.example..."
  cp .env.example .env
  echo "[IMPORTANTE] Se ha creado .env. Por favor edítalo y agrega tu GEMINI_API_KEY."
fi

# 2. Comprobar si se desea ejecutar con Docker Compose o Node directo
if [ "$1" == "--local" ]; then
  echo "[INFO] Modo local seleccionado..."
  if [ ! -d "node_modules" ]; then
    echo "[INFO] Instalando dependencias de Node.js..."
    npm install
  fi
  echo "[INFO] Iniciando servidor con Node.js..."
  npm start
else
  # Modo por defecto para VM: Docker Compose
  if command -v docker &> /dev/null && docker compose version &> /dev/null; then
    echo "[INFO] Docker y Docker Compose detectados."
    echo "[INFO] Levantando servicios con docker compose..."
    docker compose up --build -d
    echo "=================================================="
    echo " Servidor iniciado en segundo plano:"
    echo " API: http://localhost:3000"
    echo " Documentación Swagger: http://localhost:3000/api/docs"
    echo " Ver logs: docker compose logs -f api"
    echo "=================================================="
  elif command -v node &> /dev/null; then
    echo "[AVISO] Docker no detectado o no disponible. Usando Node.js local..."
    if [ ! -d "node_modules" ]; then
      npm install
    fi
    npm start
  else
    echo "[ERROR] No se encontró Docker ni Node.js instalado en el sistema."
    echo "Por favor instala Docker o Node.js v18+ para continuar."
    exit 1
  fi
fi
