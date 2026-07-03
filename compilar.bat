@echo off
setlocal enabledelayedexpansion
echo.
echo ╔══════════════════════════════════════════╗
echo ║        Vela Studio — Build Script        ║
echo ╚══════════════════════════════════════════╝
echo.

:: ── Pre-flight checks ───────────────────────────────────────────────────────
where pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [ERROR] PyInstaller no encontrado.
    echo         Instálalo con:  pip install pyinstaller
    pause & exit /b 1
)

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python no encontrado en PATH.
    pause & exit /b 1
)

:: ── 1. Convert logo.png → logo.ico ──────────────────────────────────────────
echo [1/5] Generando logo.ico...
python -c ^
  "from PIL import Image; img=Image.open('logo.png').convert('RGBA'); img.save('logo.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(256,256)])" ^
  2>nul
if not exist logo.ico (
    echo       logo.ico no creado — se usará icono por defecto.
)

:: ── 2. Run PyInstaller ───────────────────────────────────────────────────────
echo [2/5] Compilando con PyInstaller ^(esto puede tardar varios minutos^)...
echo.

pyinstaller ^
  --name VelaStudio ^
  --noconsole ^
  --icon logo.ico ^
  --add-data "templates;templates" ^
  --add-data "logo.png;." ^
  --collect-all whisper ^
  --collect-all tiktoken ^
  --collect-all tiktoken_ext ^
  --collect-all groq ^
  --collect-all edge_tts ^
  --hidden-import pystray._win32 ^
  --hidden-import pydub ^
  --hidden-import httpx ^
  --hidden-import httpcore ^
  --hidden-import anyio ^
  --hidden-import sniffio ^
  --hidden-import certifi ^
  --exclude-module chatterbox ^
  --exclude-module transformers ^
  --exclude-module tensorflow ^
  --exclude-module keras ^
  --exclude-module tensorboard ^
  --exclude-module matplotlib ^
  --exclude-module IPython ^
  --exclude-module notebook ^
  --exclude-module pytest ^
  --noconfirm ^
  app.py

if errorlevel 1 (
    echo.
    echo [ERROR] PyInstaller falló. Revisa el log arriba.
    pause & exit /b 1
)

:: ── 3. Bundle ffmpeg ─────────────────────────────────────────────────────────
echo.
echo [3/5] Buscando ffmpeg...
if exist ffmpeg.exe (
    echo       Copiando ffmpeg.exe...
    copy /Y ffmpeg.exe "dist\VelaStudio\ffmpeg.exe" >nul
) else (
    where ffmpeg >nul 2>&1
    if not errorlevel 1 (
        echo       Copiando ffmpeg desde PATH...
        for /f "delims=" %%i in ('where ffmpeg') do (
            copy /Y "%%i" "dist\VelaStudio\ffmpeg.exe" >nul
            goto :ffmpeg_done
        )
    ) else (
        echo       [AVISO] ffmpeg.exe no encontrado — la transcripción necesita ffmpeg en PATH.
        echo                Descárgalo de https://ffmpeg.org/download.html y ponlo en dist\VelaStudio\
    )
)
:ffmpeg_done

if exist ffprobe.exe (
    copy /Y ffprobe.exe "dist\VelaStudio\ffprobe.exe" >nul
) else (
    where ffprobe >nul 2>&1
    if not errorlevel 1 (
        for /f "delims=" %%i in ('where ffprobe') do (
            copy /Y "%%i" "dist\VelaStudio\ffprobe.exe" >nul
            goto :ffprobe_done
        )
    )
)
:ffprobe_done

:: ── 4. Clean up temp files ───────────────────────────────────────────────────
echo [4/5] Limpiando archivos temporales...
if exist build rd /s /q build
if exist logo.ico del logo.ico

:: ── 5. Done ──────────────────────────────────────────────────────────────────
echo [5/5] Compilación completada.
echo.
echo ╔══════════════════════════════════════════╗
echo ║  Ejecutable listo en: dist\VelaStudio\   ║
echo ║  Abre:  dist\VelaStudio\VelaStudio.exe   ║
echo ╚══════════════════════════════════════════╝
echo.
echo Nota: los modelos de Whisper se descargan al primer uso
echo       y se guardan en %%APPDATA%%\Transcriber\
echo.
pause
