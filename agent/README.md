# AINGEL para Windows

Agente de voz para la computadora. La persona lo descarga desde AINGEL (Personalizar → «AINGEL en tu PC»),
lo instala y lo conecta con su cuenta. Luego presiona **Alt + Shift + A** (o el icono AINGEL del menú Inicio),
habla, y AINGEL actúa y responde en voz alta.

Qué hace: abre programas y sitios, pone videos de YouTube, pausa y sube el volumen, describe y lee la pantalla,
describe la imagen de la ventana de enfrente (trazos, sin interpretar), hace clic en lo que la persona nombra,
escribe y presiona teclas, cambia, minimiza y cierra ventanas, busca y abre archivos, bloquea, suspende, apaga
y dice la batería. Pide confirmación antes de enviar, pagar, borrar, apagar o reiniciar.

Qué guarda: solo el código de conexión con la cuenta, cifrado para el usuario de Windows (DPAPI, en
`HKCU\Software\AINGEL`). Envía audio, texto y capturas de pantalla al servidor de AINGEL solo cuando la persona
le habla. El registro `%LOCALAPPDATA%\AINGEL\errores.log` guarda errores del programa, nunca lo que se dice o se ve.

## Instalar

`AINGEL-Setup.exe` pide permisos de administrador e instala en `C:\Program Files\AINGEL` para todos los usuarios,
con inicio automático, menú Inicio y «Agregar o quitar programas». También pide a Chrome, Edge y Brave que instalen
la extensión de AINGEL desde el servidor (`.crx` firmado y `update.xml`, como Atalaya); la extensión se conecta sola
a la cuenta cuando la persona abre AINGEL en el navegador. Si se niega el permiso, se instala solo para
el usuario actual. Al abrirse por primera vez abre AINGEL en el navegador con un código: la persona inicia
sesión y presiona «Conectar». Opciones: `--stop` (detener), `--listen` (escuchar), `--forget` (desconectar),
`--uninstall`.

## Compilar

```powershell
.\agent\build.ps1                                # para https://aingel.mapatechstudio.com
.\agent\build.ps1 -Server http://127.0.0.1:5173  # para pruebas locales
```

Deja `web\public\downloads\AINGEL-Setup.exe` y `web\public\downloads\extension\` (`aingel.crx`, `update.xml`).
Necesita la clave `.local\aingel-extension.pem`. En producción se copia a
`${AINGEL_ASSETS_DIR}/downloads/` (ver `deploy/README.md`). Para desarrollo: `python agent\aingel_main.py --agent`.

El ejecutable no está firmado: Windows SmartScreen muestra «Windows protegió su PC» → «Más información» →
«Ejecutar de todas formas» hasta que se firme con un certificado de firma de código.
