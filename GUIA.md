# PC Local Tracker: guía rápida

## Instalarlo
1. Haz doble clic en **Instalar PC Local Tracker.exe** y acepta el permiso de Windows.
2. Deja marcado «Iniciar con Windows» y pulsa **Instalar**. No necesita internet.

Desde ese momento recopila datos en segundo plano, aunque no tengas la página abierta. Si había un historial en la carpeta `datos`, junto al instalador, se copia al programa la primera vez.

## Usarlo
- **Ver el panel:** haz clic en el icono junto al reloj (quizá dentro de la flecha ^), o abre «PC Local Tracker» desde el menú Inicio o el escritorio. Se abre en `http://127.0.0.1:8765`. Puedes cerrar la página cuando quieras.
- **Opciones:** clic derecho en el icono. Ahí puedes activar o quitar «Iniciar con Windows» y salir. Si sales, deja de recopilar datos hasta que lo abras o vuelvas a entrar en Windows.
- **Si se cierra por un error,** se vuelve a abrir solo.
- **Segundo monitor:** arrastra allí la ventana del navegador y pulsa F11.

## Permisos de administrador
El programa ya arranca con ellos, sin preguntar cada vez. Los necesita para la temperatura y los vatios de la CPU, los ventiladores de la placa, los FPS, y las horas de uso, los errores y algunas temperaturas de los discos.

La CPU y la placa necesitan además **PawnIO**, un controlador de bajo nivel. Ya está instalado en este PC (28/12/2026). En otro PC, abre PowerShell y ejecuta `winget install --id namazso.PawnIO -e`. Si juegas a algo con un antitrampas muy estricto, comprueba antes que lo acepte. Se desinstala desde Configuración > Aplicaciones.

## Bueno saberlo
- **Solo lectura:** no cierra programas ni cambia ajustes de Windows. Solo escribe en su carpeta de datos.
- **Privado:** solo se abre desde este PC. Por eso el diseño se adapta al móvil, pero el móvil no puede conectarse.
- **Tráfico que genera:** un ping cada 2 segundos a 1.1.1.1 (y a 8.8.8.8 si falla) y otro a tu router. El test de velocidad usa Cloudflare y solo funciona cuando lo pulsas.
- **Consumo de datos e historial:** cuentan mientras el programa está en marcha, aunque no tengas la página abierta.
- **Avisos:** se configuran en la pestaña Avisos. Windows los muestra aunque no tengas la página abierta. Durante un juego, «No molestar» puede silenciarlos.
- **Quitar avisos:** el botón «Quitar» los borra de la parte de arriba. Siguen guardados en la pestaña Avisos, donde puedes volver a mostrarlos. El número junto a «Avisos» indica cuántos siguen activos. Un disco lleno que hayas quitado no vuelve a salir arriba hasta que se libere espacio y se llene otra vez; los de temperatura y conexión salen cada vez que ocurren.
- **"No disponible":** el sensor no se puede leer; el motivo aparece al lado. Nunca se muestran datos inventados.

## Si algo falla
- **"Panel cerrado" en la página:** abre «PC Local Tracker» desde el menú Inicio.
- **No arranca:** el motivo está en `C:\ProgramData\PC Local Tracker`, en `panel.log` y `programa.log`.
- **Copia del historial:** está en `C:\ProgramData\PC Local Tracker\historial.db`. Sal del programa antes de copiarlo.
- **Actualizar:** ejecuta el instalador nuevo encima. El historial se conserva.
- **Desinstalar:** Configuración > Aplicaciones > PC Local Tracker. Te deja elegir si borras también el historial.

## Juegos
- El panel reconoce los juegos de Steam y los que Windows tiene registrados como juego. Si falta alguno, márcalo en la pestaña Juegos.
- Los FPS los mide PresentMon (Intel) desde fuera, sin tocar el juego. Necesita permisos de administrador, que el programa ya tiene.
- Al cerrar el juego se guardan los picos y los FPS medios, si has jugado más de un minuto.
- Puedes tener varios juegos abiertos (hasta 4) y ver los FPS de cada uno. Los picos y los FPS medios se apuntan solo al que tienes delante, así que el que dejas de fondo no se mezcla.

## Horas de juego
- Elige **Día**, **Semana** (de lunes a domingo), **Mes**, **Año** o **Todo**, y muévete con las flechas o la lista para revisar cualquier fecha registrada.
- Pulsa una barra o una fecha del detalle para entrar en ella: de un año a un mes, y de un mes a un día.
- **Clasificación:** los tres más jugados del periodo y la lista completa, con el top 10, 50, 100 o todos.
- **Buscar juego:** al pulsar en el buscador salen todos los juegos registrados. Elige uno para ver solo sus horas; quita el filtro con el botón «✕».
- El registro no se borra con el tiempo. Está en el mismo archivo que el resto del historial.
- Cada juego tiene su color. Pasa el ratón por un trozo de la barra (o tócalo) para ver las horas de ese juego. Los cinco más jugados del año tienen color propio; el resto se junta en gris como «Otros juegos», y al pasar por encima se ve cada uno.
- Cuenta todo el tiempo que el juego está en marcha, también minimizado o de fondo (útil para los juegos idle). **Delante** es la parte con su ventana en primer plano.
- Si tienes dos juegos a la vez, suman los dos: el total del día puede ser mayor que las horas que has estado en el PC.
- Con el PC suspendido no cuenta.
- Solo se mide con el programa en marcha. Lo jugado antes de tener esta pestaña no aparece.

## Alarmas y cuentas atrás
- Suenan desde el propio panel, aunque el navegador esté cerrado. El programa debe estar en marcha y el PC encendido, sin suspender.
- Si el panel estaba cerrado a la hora, no suena después: lo verás anotado en Alarmas y en Avisos.
- El sonido calla solo a los 3 minutos. El aviso sigue en pantalla hasta que pulses «Parar» o «Posponer 5 min».

## Consumo eléctrico y coste
Está al final de la pestaña Historial. Es una estimación, no lo que marca el contador.
- **Se mide:** los vatios del procesador y de la tarjeta gráfica, cada segundo.
- **Se estima:** los monitores encendidos, el resto del equipo (35 W) y lo que pierde la fuente. Cada monitor empieza con 30 W, o con el dato del fabricante si el programa lo conoce.
- **Otros componentes:** en «Datos para el cálculo» puedes añadir a mano lo que falte, como una refrigeración líquida, con su nombre y sus vatios. Se suman al resto del equipo mientras está encendido.
- **Precio:** empieza en 0,20 €/kWh, una media aproximada de la tarifa regulada (PVPC) de 2026 con impuestos. Cambia ese y los demás valores en «Datos para el cálculo», con los de tu factura. Los cambios valen desde hoy, salvo que marques «Aplicar también a los días anteriores».
- **Sesión:** termina cuando el equipo pasa más de 10 minutos apagado, suspendido o con el programa cerrado.
- **Registro:** se guarda por horas y no se borra con el tiempo. Pulsa una barra o una fecha para entrar en ese mes o día.

## Calculadora
- Escribe con los botones o con el teclado: **Intro** calcula, **Retroceso** borra una cifra y **Esc** borra todo. Primero hace las multiplicaciones y divisiones.
- **Pegar números:** usa Ctrl+V o el botón «Pegar». Reconoce `1.234,56`, `1,234.56`, `1 234,56` y símbolos como €. Si un número puede leerse de dos formas, como `1.234`, sigue el formato elegido, te avisa y puedes cambiarlo con un botón. Si pegas varios números sueltos, los suma.
- **Porcentajes rápidos:** con un número en la calculadora, muestra a la vez el 5 %, 10 %, 21 %… Puedes calcularlo, sumarlo, descontarlo o quitarlo si ya venía incluido (como el IVA).
- Con la tecla **%**, `200 + 10%` da 220.
- **Registro:** cada resultado queda anotado. Al cambiar el día, o la próxima vez que abras el panel, te pregunta si lo exportas en TXT o lo borras. Nunca se borra sin preguntar.
- El sonido se quita con la casilla «Sonido».

## Minimizar tarjetas
La flecha de la esquina cierra o abre cada tarjeta. Las cerradas pasan al final de su grupo y se recuerdan en ese navegador.

## Descargas: qué se puede ver

| Origen | Progreso y tiempo restante | Velocidad |
|---|---|---|
| Steam | Sí, se actualiza cada cierto tiempo | Sí, la que Steam anota cada minuto |
| Firefox, Chrome, Edge, Opera | No: no comunican el tamaño total | Sí |
| qBittorrent | Sí, si activas su interfaz web | Sí |
| BitTorrent, Epic, Battle.net, EA, GOG, Ubisoft | No | No |

De los navegadores se vigilan las carpetas Descargas y Escritorio. No se lee su historial.

**Activar qBittorrent (opcional):** Opciones > Interfaz web > marca "Interfaz de usuario web", pon `127.0.0.1` como dirección IP y marca "Omitir autenticación para clientes en el host local".

## Dispositivos
- El historial anota lo que conectas y quitas. Lo que cambie con el panel cerrado se anota al abrirlo.
- "Conectado" en audio significa que Windows lo tiene disponible. Unos auriculares inalámbricos apagados pueden seguir saliendo si su receptor está enchufado.
- La búsqueda de equipos en tu red solo se hace cuando pulsas el botón.

## Licencias
El programa incluye LibreHardwareMonitor, PresentMon y otros programas libres. Sus licencias están en `C:\Program Files\PC Local Tracker\licencias`.

## Para quien quiera cambiar el código
El código está en `app` e `instalador`. `instalador\construir.ps1` vuelve a crear el instalador; necesita la carpeta `.venv`, que prepara `iniciar.bat`. Con el programa instalado, `iniciar.bat` solo abre el panel instalado.
