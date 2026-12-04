# Integración «libera todo» (rama `claude/libera-todo`)

Base: el trabajo de Claude (`83f4b0e`): acceso abierto, Gemini + ElevenLabs y AINGEL para Windows. Este árbol
integra archivos seleccionados de `origin/main` (`43eb0b0`), pero esa rama aún no se ha fusionado en su historial.
El árbol es candidato de trabajo y no se debe desplegar hasta completar las comprobaciones y la integración ordenada.

## Cuotas para los proveedores actuales

La cuota Redis conserva las claves globales anteriores y añade límites por cuenta; Gemini reserva por cada intento,
ElevenLabs reserva por síntesis y Live reserva al abrir y periódicamente mientras envía contenido, con límites de
flujo de audio y vídeo. Se niega la llamada en producción si falta la cuenta o Redis falla. Valores por cuenta:
`AINGEL_PROVIDER_USER_LIMIT_PER_MINUTE` (5 por defecto) y `AINGEL_PROVIDER_USER_LIMIT_PER_DAY` (50 por defecto).
Se preservan las variables globales `AINGEL_META_LIMIT_PER_MINUTE` y `AINGEL_META_LIMIT_PER_DAY` del servidor.

Las cuotas Redis cuentan operaciones. Google AI Studio muestra un límite de inversión mensual de USD 3 para el
proyecto de la clave y ElevenLabs un límite de USD 3 por período de renovación para la clave de AINGEL. El límite
de Google es experimental y puede superarse durante la demora de procesamiento. Redis 7 aislado superó concurrencia,
separación por cuenta y fallo de conexión. El despliegue aún requiere las verificaciones de producción.

## Traído de main

- **Migraciones de producción, idénticas:**
  - `care` 0007 a 0010 (consentimiento por persona, servicio de voz, feedback de señas, territorio);
  - `assistance` 0001 y 0002 (registro de uso de Meta).
  - Los modelos correspondientes están en `care/models.py` y `assistance/models.py` solo para que la base de producción
    siga siendo compatible. Nada los usa para bloquear funciones.
- **`KnownFace`:** la migración pasa de `0007_known_face` a `0011_known_face`, después de las de producción. Probado
  sobre una base migrada con main: solo se aplica `0011` y los perfiles existentes siguen funcionando.
- **`LICENSE`** y la sección «Licencia» del README.
- **Despliegue:**
  - `Dockerfile.web`: nginx legible por el usuario sin privilegios, con `nginx -t` en el build. Arregla el 502.
  - `Dockerfile.backend`: código legible para el UID 10001.
  - `deploy/tests/test_web_image.py`.
  - Las descargas (`/downloads/`) siguen en `nginx.conf` y `compose.yaml`.
- **`.github/workflows/ci.yml`**, adaptado:
  - sin Redis de cuotas Meta ni Desktop .NET;
  - con `build:extension`;
  - con un trabajo que compila el agente de Windows.

## No traído (choca con el acceso abierto o lo reemplaza otra pieza)

- Consentimientos por finalidad, declaración de adulto, territorios restringidos y cuotas/acceso de Meta. Las tablas
  existen, pero no se piden ni se consultan.
- Proveedores Meta: se mantienen Gemini y ElevenLabs.
- AINGEL Desktop (.NET) se restauró con endpoints Gemini para visión profunda y documentos. Las sesiones temporales
  se cifran y comprueban la cuenta; lectura, búsqueda, transcripción y seguimiento pasan pruebas locales. Subtítulos
  usan ElevenLabs en vez de Meta. El cliente completo todavía debe probarse con el servidor final antes de distribuirlo.
- Documentos de main (su `PageView` choca con el de esta rama) y el registro de señas revisadas.
- `Caddyfile.example`: el cambio solo quita la cabecera de país usada por territorios.

## Verificado (2026-12-03)

- Backend: 127 pruebas OK y `makemigrations --check` sin cambios.
- `deploy/tests`: 5 pruebas OK.
- Web: `typecheck`, `build` y `build:extension` OK.
- `agent/` compila.
- No se construyeron las imágenes Docker en esta PC.

## Desplegar (después de aprobar el commit)

1. En el servidor, actualizar el código a esta rama y seguir «Puesta en marcha» de `deploy/README.md`. `migrate`
   solo aplicará `care.0011_known_face`.
2. Copiar `web\public\downloads\` (instalador, `.crx` y `update.xml`) a `${AINGEL_ASSETS_DIR}/downloads/`.
3. Respaldar `.local/aingel-extension.pem`: es la clave que fija el id de la extensión.
4. Para que la extensión se instale sola en PCs de casa, publicarla en la Chrome Web Store y usar
   `AINGEL_EXTENSION_SOURCE=store` (ver «AINGEL para Windows y la extensión» en `deploy/README.md`).
