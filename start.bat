@echo off
REM ==============================================================================
REM Script de inicio para Windows - APInyc PostGIS Gemini
REM ==============================================================================

echo ==================================================
echo   Iniciando API PostGIS + Gemini (NYC Dataset)    
echo ==================================================

IF NOT EXIST .env (
    echo [AVISO] No se encontro el archivo .env. Creando a partir de .env.example...
    copy .env.example .env
    echo [IMPORTANTE] Se ha creado .env. Por favor editalo y agrega tu GEMINI_API_KEY.
)

IF "%1"=="--local" GOTO RUN_LOCAL

where docker >nul 2>nul
IF %ERRORLEVEL% EQU 0 (
    echo [INFO] Docker detectado. Levantando con docker compose...
    docker compose up --build -d
    echo ==================================================
    echo  Servidor iniciado en segundo plano:
    echo  API: http://localhost:3000
    echo  Documentacion Swagger: http://localhost:3000/api/docs
    echo  Ver logs: docker compose logs -f api
    echo ==================================================
    goto END
)

:RUN_LOCAL
where node >nul 2>nul
IF %ERRORLEVEL% EQU 0 (
    echo [INFO] Ejecutando con Node.js local...
    IF NOT EXIST node_modules (
        echo [INFO] Instalando dependencias...
        call npm install
    )
    call npm start
    goto END
)

echo [ERROR] No se encontro Docker ni Node.js instalado.
exit /b 1

:END
