@echo off
echo [1/3] Cerrando procesos Python en puerto 5000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":5000"') do (
    taskkill /F /PID %%a >nul 2>&1
)

echo [2/3] Limpiando cache de bytecode...
if exist __pycache__ rd /s /q __pycache__

echo [3/3] Iniciando servidor...
python -B app.py
