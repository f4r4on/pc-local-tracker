# PC Local Tracker para Mac: guía rápida

Necesita un Mac con chip Apple (M1 o posterior) y macOS 13 o posterior. En un Mac con Intel no funciona.

## Instalarlo
1. Abre **PC Local Tracker para Mac.dmg** y arrastra la app a **Aplicaciones**.
2. Ábrela desde Aplicaciones. La primera vez macOS la bloquea, porque no lleva la firma de pago de Apple. Cierra el aviso sin moverla a la papelera.
3. Ve a **Ajustes del Sistema > Privacidad y seguridad**, baja hasta el final y pulsa **Abrir igualmente**.
4. Elige si quieres que se inicie con el Mac.

macOS te pedirá algunos permisos. Puedes negarlos; el resto del panel seguirá funcionando:

| Permiso | Para qué |
|---|---|
| Notificaciones | Avisos y alarmas en pantalla |
| Carpeta Descargas | Ver las descargas en curso. Solo mira el tamaño de los archivos |
| Red local | Ping a tu router y buscar equipos en tu red |

## Usarlo
- **Ver el panel:** pulsa el icono con forma de latido en la barra de menús y elige «Abrir el panel». Se abre en `http://127.0.0.1:8765`.
- **Iniciar con el Mac y salir:** están en ese mismo menú. Si sales, deja de recopilar datos.
- **Si se cierra por un error,** se vuelve a abrir solo.

No necesita contraseña de administrador.

## Qué cambia respecto a Windows

| Dato | En Mac |
|---|---|
| Temperatura, vatios y frecuencia del procesador y la gráfica | Sí, con macmon |
| Ventiladores | Sí, si el Mac tiene y están girando |
| Memoria de la gráfica | La que está usando: en estos Mac es la misma RAM |
| FPS de los juegos | No: macOS no deja medirlos desde otro programa |
| Horas de juego y picos | Sí |
| Temperatura, desgaste y horas de los discos | No: macOS no los ofrece. La salud general sí, si el disco la comunica |
| Uso de disco de los procesos del sistema | No |
| Descargas de Safari | Sí, con porcentaje y tiempo restante |
| Descargas de Chrome, Edge y Firefox | Velocidad y tamaño descargado, sin porcentaje |

- **Juegos:** reconoce los de Steam y las apps que se publican como juego. Si falta alguno, márcalo en la pestaña Juegos.
- **Dispositivos:** los USB y mandos se miran cada 6 segundos; los monitores, el audio y el Bluetooth, cada minuto.
- **Espacio libre:** puede ser menor que el del Finder, que también cuenta lo que macOS podría borrar si hiciera falta.

## Consumo eléctrico y coste
Está al final de la pestaña Historial. Es una estimación, no lo que marca el contador.
- **Se mide:** los vatios del procesador y de la tarjeta gráfica, cada segundo.
- **Se estima:** los monitores encendidos, el resto del equipo (8 W) y lo que pierde el alimentador. Cada monitor empieza con 30 W, o con el dato del fabricante si el programa lo conoce.
- **Otros componentes:** en «Datos para el cálculo» puedes añadir a mano lo que falte, como una refrigeración líquida, con su nombre y sus vatios. Se suman al resto del equipo mientras está encendido.
- **Precio:** empieza en 0,20 €/kWh, una media aproximada de la tarifa regulada (PVPC) de 2026 con impuestos. Cambia ese y los demás valores en «Datos para el cálculo», con los de tu factura. Los cambios valen desde hoy, salvo que marques «Aplicar también a los días anteriores».
- **Sesión:** termina cuando el equipo pasa más de 10 minutos apagado, suspendido o con el programa cerrado.
- **Registro:** se guarda por horas y no se borra con el tiempo. Pulsa una barra o una fecha para entrar en ese mes o día.

## Si algo falla
- **No arranca:** el motivo está en `Biblioteca/Application Support/PC Local Tracker`, dentro de tu carpeta de usuario, en `panel.log` y `programa.log`. En el Finder: menú Ir > Ir a la carpeta, y pega `~/Library/Application Support/PC Local Tracker`.
- **Copia del historial:** es el archivo `historial.db` de esa carpeta. Sal del programa antes de copiarlo.
- **Actualizar:** sal del programa y arrastra la app nueva encima. El historial se conserva.
- **Desinstalar:** quita «Iniciar con el Mac» en el menú, sal y arrastra la app a la papelera. Para borrar también el historial, borra esa carpeta.

## Licencias
La app incluye macmon, Python y otros programas libres. Sus licencias están en la carpeta **Licencias** del archivo `.dmg`.

Lo demás (alarmas, avisos, horas de juego, tarjetas) funciona como en la [guía de Windows](GUIA.md).
