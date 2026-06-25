@echo off
REM ============================================================
REM  Centro de Busqueda Bancaria - JLL Finance
REM  Arranque local en Windows. Doble clic para iniciar.
REM ============================================================
cd /d "%~dp0"

echo.
echo  Centro de Busqueda Bancaria - iniciando...
echo.

REM crear entorno virtual la primera vez
if not exist ".venv\" (
    echo  Primera ejecucion: creando entorno e instalando dependencias...
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m pip install --upgrade pip
    pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
)

echo.
echo  Servidor en:  http://localhost:8000
echo  Cierra esta ventana para detener la app.
echo.

REM abrir el navegador y arrancar el servidor
start "" http://localhost:8000
python -m uvicorn app:app --host 127.0.0.1 --port 8000
