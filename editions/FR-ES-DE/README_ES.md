# S+TTS Reader 1.1 · FR/ES/DE

Lectura en voz alta sin conexión y búsqueda de texto completo para The Witcher 3.

## Requisitos e instalación

Necesitas Windows x64, The Witcher 3 5.02 de Steam en DirectX 12 (ejecutable `5.0.17.31492`) y TW3SE 1.4.3 instalado por separado. Las versiones posteriores de TW3SE deben ser compatibles con esa versión del juego. DirectX 11 y la edición Classic quedan fuera de las pruebas de esta versión. [Descarga e instrucciones de TW3SE](https://www.nexusmods.com/witcher3/mods/13837).

Silero requiere el redistribuible de Microsoft Visual C++ x64. Si Windows avisa de que falta una biblioteca de MSVC, instala la versión x64 más reciente. [Descarga de Microsoft](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

Cierra el juego y el lector, extrae el ZIP completo y ejecuta `INSTALL.cmd`. Selecciona la carpeta del juego que contiene `bin` y `content`. Inicia el juego en DX12. Normalmente TW3SE inicia el lector automáticamente. Si el inicio automático de Lua está desactivado, ejecuta `START_READER.cmd` desde `Mods\modSTTSRuntime\reader`. Mantén habilitadas las funciones nativas de TW3SE.

## Registro del juego y opciones de inicio

Añade `-debugscripts` antes de iniciar el juego. En Steam, abre **Propiedades → General → Opciones de lanzamiento**. En GOG Galaxy, abre **Gestionar instalación → Configurar → Ejecutables y argumentos personalizados** y añade la opción a la entrada de DX12. Reinicia el juego después de cambiarla.

El lector usa `The Witcher 3/scriptslog.txt` en la carpeta Documentos actual de Windows. Si el registro está en otra ubicación, crea `work/reader-settings.json` en la carpeta del lector instalado e indica una ruta absoluta, por ejemplo `{"script_log_path":"D:/Witcher logs/scriptslog.txt"}`. Reinicia el lector después de editar el archivo. La ruta usada aparece en `work/startup.log`. Si el panel indica que falta el registro, que no puede acceder a él o que no recibe eventos del juego, comprueba la opción de inicio, la ruta y el acceso al archivo. El lector reanuda la recepción cuando puede leer el registro y el juego escribe eventos nuevos.

## Idiomas y voces

Este paquete utiliza Silero en la CPU.

- Francés — `fr_0` (predeterminada), `fr_1`, `fr_2`, `fr_3`, `fr_4`, `fr_5`.
- Español — `es_0` (predeterminada), `es_1`, `es_2`.
- Alemán — `bernd_ungerer` (predeterminada), `eva_k`, `friedrich`, `hokuspokus`, `karlsson`.

La voz sigue el **idioma del texto** del juego. Si lo cambias, cierra el juego por completo y vuelve a iniciarlo antes de cargar una partida. Para pasar a EN/RU o CN, cierra el juego y el lector, extrae el otro ZIP completo y ejecuta su `INSTALL.cmd` en la misma carpeta del juego. El instalador sustituye el paquete anterior y conserva los ajustes compatibles y las voces guardadas.

## Lectura y búsqueda

- Abre un libro o una nota del inventario, o selecciona una entrada en Bestiario, Personajes o Libros. Usa **Leer**, **Pausa/Continuar** y **Parar**. En el menú del engranaje puedes ajustar el volumen, la velocidad (0,7–1,7×) y la voz. Pausa la lectura antes de cambiar de voz.
- Teclas físicas de la distribución estadounidense por defecto — `[` para leer, `\` para pausar o continuar y `]` para parar. **P** abre o cierra la ventana del libro durante la partida. Se da prioridad al libro que está sonando, al último libro disponible abierto en la partida o a uno sin leer. El aviso normal de **V** al recoger un objeto funciona por separado.
- La lectura sigue en segundo plano al cerrar el menú. Puedes consultar otro texto y pulsar **Leer** para cambiar la lectura a esa entrada.
- Escribe en el buscador. Activa **Buscar en el texto** cuando aparezca para incluir las descripciones. Las coincidencias se marcan en dorado. El fondo resalta la frase que se está leyendo dentro del párrafo y se conserva en pausa. Puedes desplazarte por el texto manualmente.
- La lectura puede empezar mientras se genera el audio. Cuando esté lista la pista completa, verás su duración y podrás pulsar la barra para avanzar o retroceder. Si se agota el audio disponible, la lectura continúa cuando esté lista la siguiente parte.

## Actualización, desinstalación y ayuda

Cierra el juego y el lector antes de actualizar. Extrae el ZIP nuevo completo y ejecuta `INSTALL.cmd`. Para desinstalar, ejecuta `UNINSTALL.cmd` desde la carpeta del lector instalado. Conserva las copias de seguridad de `STTS-Backups`.

Si el lector no aparece, comprueba DX12, la versión y las funciones nativas de TW3SE, y que el mod esté activado. Revisa `work\startup.log` y `work\reader.log` en la carpeta del lector. Si falla el inicio automático, prueba el arranque manual. Si el lector pide otro paquete, instala el correspondiente al idioma del texto. El pegado depende del juego y del método de entrada. La búsqueda respeta los filtros de la pantalla.
