# Transcriber

Transcripción, traducción y síntesis de voz para video — todo local, sin suscripciones.

Subís un video, Whisper transcribe el audio en español, Groq traduce los subtítulos a más de 13 idiomas, y Edge TTS (o tu propia voz clonada con ChatterboxTTS) genera el audio doblado. Todo corre en tu máquina.

---

## Características

- **Transcripción automática** con OpenAI Whisper (modelos Tiny → Large-v3)
- **Traducción** a 13 idiomas vía Groq API (con fallback automático entre modelos)
- **Síntesis de voz** con Edge TTS (6 voces neurales de Microsoft, sin costo)
- **Clonación de voz** con ChatterboxTTS — clona la voz del locutor del video
- **Avatares de voz** — entrenás un perfil de voz una vez y lo reutilizás en todos los proyectos
- **Editor de subtítulos** integrado con preview en video
- **Exportación** en SRT, VTT, MP3 y video con audio doblado
- **Proyectos persistentes** — todo se guarda localmente en `%APPDATA%\Transcriber`
- Funciona **completamente offline** (excepto traducción y Edge TTS)

### Idiomas soportados

🇪🇸 ES · 🇺🇸 EN · 🇫🇷 FR · 🇩🇪 DE · 🇮🇹 IT · 🇧🇷 PT · 🇯🇵 JA · 🇨🇳 ZH · 🇰🇷 KO · 🇷🇺 RU · 🇸🇦 AR · 🇳🇱 NL · 🇵🇱 PL · 🇹🇷 TR

---

## Requisitos

- Python 3.10 o superior
- ffmpeg en el PATH
- Cuenta gratuita en [Groq](https://console.groq.com) para traducción

---

## Instalación

```bash
git clone https://github.com/tu-usuario/transcriber.git
cd transcriber
pip install -r requirements.txt
```

Para clonación de voz (opcional):

```bash
pip install chatterbox-tts
```

---

## Uso

```bash
python app.py
```

Abrí [http://localhost:5000](http://localhost:5000) en el navegador.

### Flujo básico

1. **Crear proyecto** → subir video
2. **Transcribir** — Whisper genera los subtítulos en español
3. **Traducir** — seleccionás el idioma destino, Groq traduce
4. **Generar audio** — Edge TTS sintetiza la voz en el idioma elegido
5. **Exportar** — SRT/VTT, MP3 o video con audio doblado integrado

### Avatares de voz

Los avatares permiten reutilizar una voz clonada en múltiples proyectos sin reentrenar cada vez:

1. Ir a **Avatares** en el home
2. Crear un avatar con nombre, foto (opcional) y 1-3 videos de referencia
3. Esperar el entrenamiento (~1 min)
4. En el editor, seleccionar el avatar en el paso de síntesis

---

## Configuración

Desde el ícono ⚙️ en el home:

| Opción | Descripción |
|---|---|
| API Key de Groq | Necesaria para traducción. Gratuita en [console.groq.com](https://console.groq.com) |
| Carpeta de proyectos | Dónde se guardan los archivos en disco |
| Usar voz clonada | Activa ChatterboxTTS para clonar la voz del video |

---

## Estructura del proyecto

```
transcriber/
├── app.py              # Backend Flask + lógica de transcripción/traducción/síntesis
├── requirements.txt
└── templates/
    └── index.html      # Frontend (SPA, sin frameworks)
```

Los datos del usuario se guardan fuera del repo:

```
%APPDATA%\Transcriber\
├── projects/           # Un directorio por proyecto (video, SRT, audio)
├── avatars/            # Perfiles de voz entrenados (.pt)
├── exports/            # Archivos exportados
└── settings.json       # API key y preferencias
```

---

## Modelos de Whisper

| Modelo | RAM aprox. | Velocidad | Precisión |
|---|---|---|---|
| Tiny | ~150 MB | Muy rápido | Básica |
| Base | ~290 MB | Rápido | Aceptable |
| Small | ~470 MB | Equilibrado | Buena |
| Medium | ~1.5 GB | Lento | Muy buena |
| Large-v2 / v3 | ~3 GB | Muy lento | Máxima |

---

## Variables de entorno

La API key de Groq se puede configurar también como variable de entorno:

```bash
set GROQ_API_KEY=gsk_...
```

---

## Licencia

MIT
