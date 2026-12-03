# Extensión AINGEL (Chrome y Edge)

AINGEL aparece en una ventanita flotante sobre cualquier página y traduce a señas lo que se dice.

- **YouTube:** se abre sola en cada video, activa los subtítulos y signa cada frase.
- **Otros sitios con video:** usa las pistas de subtítulos del `<video>`.
- **Cualquier pestaña:** "Traducir el audio de esta pestaña" graba el sonido en trozos de 5 s, Gemini lo transcribe en el servidor y AINGEL lo signa.
- **Manejar el navegador con la voz:** desde AINGEL web, «abre YouTube», «pon un video de…», «pausa», «más fuerte», «salta el anuncio», «busca…», «léeme la página», «toca Iniciar sesión», «regresa», «cierra esa pestaña». AINGEL usa una sola pestaña para lo que abre. Antes de tocar algo que envía, compra, paga o borra, pregunta y espera un «sí».
- **Alt+Shift+A** en cualquier pestaña trae AINGEL al frente y lo pone a escuchar. Se cambia en `chrome://extensions/shortcuts`.

## Compilar

```powershell
cd E:\projects\AINGEL\web
npm run build:extension
```

El resultado queda en `web/extension/dist`.

## Instalar

1. Abre `chrome://extensions` (o `edge://extensions`).
2. Activa **Modo de desarrollador**.
3. **Cargar descomprimida** → elige `web/extension/dist`.

## Conectar

1. En AINGEL web: **Personalizar → Extensión del navegador → Crear código**.
2. En la extensión: **Conexión** → dirección del servidor (`http://127.0.0.1:5173` en local) y pega el código.

Sin conexión, la extensión signa con la regla local (palabras con seña y deletreo).

`harness.html` es una página de prueba que simula la API de Chrome para revisar la ventanita sin instalar la extensión.
