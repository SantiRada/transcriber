<p align="center">
  <img src="logo.png" width="120" alt="Vela Studio logo">
</p>

<h1 align="center">Vela Studio</h1>

<p align="center">
  Transcripción, traducción y doblaje de video con IA — 100% local, sin suscripciones.
</p>

---

Subís un video, [Whisper](https://github.com/openai/whisper) transcribe el audio,
[Groq](https://groq.com) traduce los subtítulos a más de una decena de idiomas, y
Edge TTS (o tu propia voz clonada) genera el audio doblado. Opcionalmente podés
quitar la voz original del video con Demucs. Todo el procesamiento pesado corre en
tu máquina — nada de tu video se sube a ningún lado, salvo el texto de los
subtítulos que se envía a Groq para traducir.

## Características

- **Transcripción automática** con OpenAI Whisper (modelos Tiny → Large)
- **Traducción** a múltiples idiomas vía Groq API, con cadena de fallback entre modelos
- **Síntesis de voz** con Edge TTS (voces neurales de Microsoft, sin costo)
- **Clonación de voz** opcional con ChatterboxTTS — clona la voz del locutor del video
- **Avatares de voz** — entrenás un perfil de voz una vez y lo reutilizás en todos los proyectos
- **Quitar voz del video** con Demucs (separación local de voz/instrumental)
- **Editor de subtítulos** integrado, con preview en video y panel de diseño
  (color, tipografía, tamaño, ancho, posición en 9 puntos con alineación de texto)
- **Reproductor de video** con controles propios (play/pause por clic o barra
  espaciadora, barra de progreso, volumen)
- **Exportación** de video (MP4/MKV/AVI, con subtítulos incrustados), audio (MP3)
  y subtítulos (SRT/VTT) por separado
- **Papelera** — proyectos y avatares eliminados se pueden restaurar antes de
  borrarlos definitivamente
- **Proyectos persistentes** — todo se guarda localmente en disco
- Funciona **casi completamente offline** (traducción y Edge TTS requieren internet)

## Requisitos

- Python 3.11 o superior
- [ffmpeg](https://ffmpeg.org/download.html) en el PATH
- Cuenta gratuita en [Groq](https://console.groq.com) para traducción (opcional —
  la transcripción funciona sin ella)

## Instalación

```bash
git clone https://github.com/<tu-usuario>/vela-studio.git
cd vela-studio
pip install -r requirements.txt
```

Para clonación de voz (opcional, requiere una descarga grande):

```bash
pip install chatterbox-tts
```

## Uso

```bash
python app.py
```

Abrí [http://localhost:5000](http://localhost:5000) en el navegador. En Windows
también podés usar `reiniciar.bat` para reiniciar rápido durante desarrollo.

### Flujo básico

1. **Crear proyecto** → subir un video o audio
2. **Transcribir** — Whisper genera los subtítulos en el idioma original
3. **Traducir** — elegís el idioma destino, Groq traduce
4. **Generar audio** — Edge TTS (o un avatar de voz clonada) sintetiza el doblaje
5. **Exportar** — video con subtítulos incrustados, audio o subtítulos por separado

### Avatares de voz

Los avatares permiten reutilizar una voz clonada en múltiples proyectos sin
reentrenar cada vez:

1. Ir a **Avatares** en el home
2. Crear un avatar con nombre, foto (opcional) y 1-3 videos de referencia
3. Esperar el entrenamiento (progreso en tiempo real)
4. En el editor, seleccionar el avatar en el paso de síntesis

### Papelera

Eliminar un proyecto o avatar lo mueve a su Papelera correspondiente en vez de
borrarlo al instante — desde ahí se puede restaurar o eliminar definitivamente.

## Configuración

Desde **Configuración** en la barra lateral:

| Opción | Descripción |
|---|---|
| API Key de Groq | Necesaria para traducción. Gratuita en [console.groq.com](https://console.groq.com) |
| Carpeta de proyectos | Dónde se guardan los archivos en disco |
| Usar voz clonada | Activa ChatterboxTTS para clonar la voz del video |

La API key de Groq también se puede configurar como variable de entorno:

```bash
set GROQ_API_KEY=gsk_...
```

## Modelos de Whisper

| Modelo | RAM aprox. | Velocidad | Precisión |
|---|---|---|---|
| Tiny | ~150 MB | Muy rápido | Básica |
| Base | ~290 MB | Rápido | Aceptable |
| Small | ~470 MB | Equilibrado | Buena |
| Medium | ~1.5 GB | Lento | Muy buena |
| Large-v2 / v3 | ~3 GB | Muy lento | Máxima |

## Estructura del proyecto

```
vela-studio/
├── app.py              # Backend Flask — transcripción, traducción, síntesis, export
├── templates/
│   └── index.html      # Frontend (SPA, sin frameworks)
├── requirements.txt
├── compilar.bat         # Build del ejecutable de Windows (PyInstaller)
├── installer.iss        # Script del instalador de Windows (Inno Setup)
└── CLAUDE.md            # Referencia técnica detallada
```

Los datos de usuario (proyectos, avatares, exports, `settings.json`) se generan en
tiempo de ejecución y **no** se versionan — ver [.gitignore](.gitignore). Más
detalle de arquitectura, rutas de la API y formatos de datos en [CLAUDE.md](CLAUDE.md).

## Empaquetado como ejecutable (Windows)

```bash
compilar.bat
```

Genera `dist\VelaStudio\VelaStudio.exe`. Para producir un instalador, compilá
`installer.iss` con [Inno Setup](https://jrsoftware.org/isinfo.php).

## Licencia

[MIT](LICENSE)
