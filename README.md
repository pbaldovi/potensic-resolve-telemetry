# Potensic → Resolve Telemetry

**Convertí los subtítulos SRT de un Potensic ATOM 2 en un HUD de telemetría y un mapa vectorial editables en DaVinci Resolve.**

La aplicación genera los archivos **sin abrir Resolve**. Después podés importarlos en Resolve gratuito mediante el importador Lua incluido o desde la página Fusion.

[![Resultado real exportado desde Resolve: HUD y mapa sobre un vuelo de ATOM 2](docs/results/ptsc0044-0048.jpg)](https://github.com/pbaldovi/potensic-resolve-telemetry/releases/download/v0.1.0/demo-PTSC0044-0038-0100.mp4)

## Resultados reales

Capturas exportadas desde **DaVinci Resolve 20 gratuito**, con los gráficos generados por esta aplicación sobre el video `PTSC_0044`.

**[Ver o descargar el fragmento de ejemplo (MP4, 22 segundos, 1080p)](https://github.com/pbaldovi/potensic-resolve-telemetry/releases/download/v0.1.0/demo-PTSC0044-0038-0100.mp4)** · Intervalo original **00:38–01:00**, 30 fps, H.264. Incluye el HUD y el marcador GPS animados.

| 00:38 del video original | 00:59 del video original |
| --- | --- |
| ![Telemetría y mapa a los 38 segundos](docs/results/ptsc0044-0038.jpg) | ![Telemetría y mapa a los 59 segundos](docs/results/ptsc0044-0059.jpg) |

Estas imágenes son resultados reales de Resolve. La [vista previa sintética](docs/preview.png) ilustra el diseño sobre un fondo neutro. Las capturas y el fragmento se publican con autorización del autor del vuelo; los videos completos y los SRT originales no están incluidos.

## Qué hace

- Selección de uno o varios SRT desde una interfaz de Windows en español.
- HUD con **altura, distancia y velocidad**, estilo oscuro con detalles en cian.
- Mapa con **recorrido completo y marcador de posición animado**.
- Cartografía vectorial opcional de OpenStreetMap y caché local para reutilizarla.
- Interpolación entre lecturas y aviso **GPS SIN SEÑAL** cuando no hay coordenadas válidas.
- Detección de resolución, duración y FPS a partir del MP4 homónimo.
- Vista previa con control de tiempo, exportación CSV y composiciones Fusion transparentes.
- Importador que crea una línea de tiempo nueva con tres pistas: video, HUD y mapa.

**Los archivos `.comp` son composiciones Fusion editables, no videos MOV/MP4 renderizados.** La generación no requiere instalar Resolve. La importación y el render final sí se realizan en Resolve.

## Requisitos

| Uso | Necesario |
| --- | --- |
| Ejecutable portátil | Windows 10/11 de 64 bits. Descomprimir el paquete completo y conservar `_internal` junto al `.exe`. No requiere Python. |
| Ejecutar el código fuente | Python **3.10 o posterior**, Tkinter y Pillow. Probado localmente con Python 3.13. |
| Importar los gráficos | DaVinci Resolve **20**, incluida la versión gratuita. Probado con Resolve 20 Public Beta en Windows. |
| Detectar el video | MP4/MOV al lado del SRT, con el mismo nombre base. |
| Descargar mapas nuevos | Conexión a Internet y autorización de la casilla de descarga. No hace falta una clave API. |

La fuente del diseño es **Bahnschrift**, normalmente incluida en Windows. No se distribuye con este proyecto. Si falta, elegí otra fuente en los nodos Text+ de Fusion.

El código fuente puede ejecutarse en otros sistemas que tengan Tkinter y Pillow, pero la interfaz, la apertura de carpetas y el flujo de importación se han probado en Windows.

## Instalación

### Windows: descargar el programa portátil

1. Abrí [Releases](https://github.com/pbaldovi/potensic-resolve-telemetry/releases/latest).
2. Descargá `potensic-resolve-telemetry-windows-x64.zip` desde Assets.
3. Descomprimí toda la carpeta y abrí `Generador de pistas.exe`.

No hace falta instalar Python ni tener Resolve abierto para generar las pistas.

### Desde el código fuente

```powershell
git clone https://github.com/pbaldovi/potensic-resolve-telemetry.git
cd potensic-resolve-telemetry
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python generador.py
```

Tkinter viene con el instalador oficial de Python para Windows. Si `import tkinter` falla, repará la instalación de Python e incluí Tcl/Tk.

### Compilar un ejecutable portátil

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\build.ps1
```

El paquete queda en `dist/Generador de pistas/`. Para compartirlo, comprimí **toda esa carpeta**, no solamente el ejecutable. También hay un workflow de GitHub Actions que compila y guarda un ZIP como artefacto al ejecutarlo manualmente; con un tag `v*` publica ese ZIP en una release.

## Generar las pistas

Organizá los archivos así:

```text
Mis vuelos/
  PTSC_0001.MP4
  PTSC_0001.SRT
```

1. Abrí la aplicación y pulsá **Seleccionar SRT…**. Podés elegir varios.
2. Elegí `km/h` o `m/s`. Dejá **Automático (MP4)** para conservar los FPS del video.
3. Si querés cartografía nueva, marcá la casilla de descarga. Sin marcarla, se usa el recorrido local o un mapa disponible en caché.
4. Pulsá **Generar pistas…** y elegí una carpeta de salida.
5. Revisá la vista previa y abrí la carpeta generada.

Cada ejecución crea una carpeta nueva y preserva los originales:

```text
Pistas_Resolve_FECHA_HORA/
  Importar_en_Resolve.lua
  COMO_IMPORTAR.txt
  manifest.json
  PTSC_0001/
    PTSC_0001_HUD.comp
    PTSC_0001_MAPA.comp
    Vista_previa.png
    Telemetria.csv
```

Mantené juntos los archivos generados hasta importarlos: el script Lua contiene sus rutas absolutas. Si movés la carpeta de salida o los videos antes de importar, regenerá los archivos en su ubicación definitiva.

## Importar en Resolve gratuito

### Automático: tres pistas en una línea de tiempo nueva

1. Abrí un proyecto en Resolve.
2. Abrí **Workspace → Console** y seleccioná **Lua**.
3. Ejecutá lo siguiente, reemplazando la ruta por la de tu archivo generado:

```lua
dofile([[C:/Mis vuelos/Pistas_Resolve_FECHA_HORA/Importar_en_Resolve.lua]])
```

El script importa el video y crea **V1: originales**, **V2: HUD** y **V3: mapa**. Usa el número de fotogramas que informa Resolve para alinear los clips y guarda el proyecto. Conserva las líneas de tiempo existentes.

El importador necesita el MP4/MOV homónimo del SRT. Para videos con FPS distintos, generá e importá cada grupo por separado. Esta primera versión importa las pistas de video; no agrega audio al montaje.

### Manual: importar cada composición

1. Añadí el video a una línea de tiempo con sus FPS originales.
2. Arrastrá dos **Fusion Composition** desde Effects → Toolbox → Effects a pistas superiores.
3. Ajustá su duración al video y alineá sus comienzos con el inicio original del clip.
4. Seleccioná la primera composición, abrí Fusion y usá **File → Import Fusion Composition** para cargar `_HUD.comp`.
5. Repetí con `_MAPA.comp` en la otra pista.

Las composiciones son transparentes y no necesitan un MediaIn conectado. Ajustá la duración de las composiciones al video al importarlas manualmente; la estimación offline de fotogramas puede diferir ligeramente de la interpretación de Resolve.

## Personalizar el diseño

- **Mover o escalar todo el HUD/mapa:** Transform del Inspector del clip en Edit.
- **Zoom del contenido del mapa:** nodo `MapZoom` → `Size`, dentro de Fusion. La etiqueta de escala se adapta.
- **Tipografía, tamaño o color:** nodos Text+ `Label*`, `Value*`, `Unit*`, `MapTitle`, etc.
- **Sincronización:** mover y recortar juntos los tres clips correspondientes. Si usás un fragmento del video, recortá el mismo intervalo de las superposiciones.

El diseño inicial es horizontal. Un proyecto vertical 9:16 requiere recolocar y redimensionar el HUD y el mapa; la aplicación todavía no ofrece un preset vertical.

## Datos compatibles y significado

Se espera el formato de telemetría de Potensic ATOM 2, por ejemplo:

```srt
1
00:00:00,000 --> 00:00:00,533
H:12.5m D:45m HS:0.2m/s DS:3.0m/s GPS:(1.001000,0.001000)
```

El bloque SRT anterior, las pruebas y `docs/preview.png` usan **datos sintéticos**. Las capturas de la sección «Resultados reales» y el MP4 de demostración corresponden al vuelo autorizado `PTSC_0044`.

| Campo | Interpretación usada |
| --- | --- |
| `H` | Altura con la referencia proporcionada por el dron. No se convierte a elevación sobre el nivel del mar. |
| `D` | Distancia informada por el dron; no es la longitud acumulada del recorrido. |
| `DS` | Velocidad horizontal, en m/s; se multiplica por 3,6 para mostrar km/h. |
| `HS` | Velocidad vertical, conservada en el CSV. |
| `GPS:(x,y)` | Longitud y latitud, en ese orden. `(0,0)` se trata como ausencia de señal. |

Las velocidades HS/DS se interpretan según el comportamiento observado en los SRT probados. Otros modelos o firmware pueden usar un formato o semántica diferentes. Los subtítulos SRT comunes sin estos campos y los formatos de otros fabricantes no están soportados.

Se interpolan linealmente los valores y las posiciones entre muestras. Esto suaviza la animación; no aumenta la precisión ni la frecuencia real de las mediciones. El recorrido completo del clip queda dibujado como referencia y el punto representa la posición actual. La proyección local está pensada para vuelos cortos, no para recorridos continentales o que crucen el antimeridiano.

Sin video homónimo se infieren duración y FPS a partir del SRT y la selección del usuario. El valor predeterminado es 30 fps, y en ese caso corresponde importar manualmente las composiciones.

## Mapas, privacidad y licencias de datos

La descarga está **desactivada por defecto**. Al activarla, la aplicación envía el rectángulo geográfico de la zona a `https://overpass-api.de/api/interpreter`. No envía videos ni archivos SRT completos. Esa consulta revela al servicio qué zona se está solicitando.

- Los mapas se guardan en `cache/`, junto a la aplicación, para poder reutilizarlos sin conexión.
- Si no hay mapa en caché o falla la descarga, se genera el recorrido sobre una cuadrícula local.
- La cobertura de edificios, caminos y cursos de agua depende de OpenStreetMap. No hay imágenes satelitales.
- Evitá grandes consultas o muchos archivos consecutivos con descarga: el servidor público puede limitar las solicitudes. No hay reintentos agresivos.
- Los CSV, manifiestos y composiciones generadas contienen coordenadas o rutas locales. Revisalos antes de compartirlos.

Cartografía: **© OpenStreetMap contributors**, bajo [ODbL](https://www.openstreetmap.org/copyright). La licencia MIT del código no reemplaza la licencia de esos datos. El programa incluye atribución en el mapa cuando utiliza cartografía de OSM.

## Pruebas y desarrollo

```powershell
python -m unittest discover -s tests -v
```

Las pruebas públicas son autocontenidas: generan fixtures SRT y MP4 sintéticos, no necesitan Resolve, Internet ni archivos de un vuelo personal. Cubren parsing, metadatos de video, archivos sin GPS, caché, generación offline, referencias de nodos y opciones de FPS.

Antes de publicar esta versión se probó la generación con doce SRT reales de ATOM 2 y la importación de una composición generada en Resolve 20 gratuito. Esos archivos personales no forman parte del repositorio.

## Licencia y contribuciones

Código bajo [MIT](LICENSE). Se agradecen issues y pull requests. Al informar un problema, indicá versión de Resolve, sistema operativo y modelo/firmware del dron; usá una muestra sintética o eliminá coordenadas privadas antes de adjuntar un SRT.

Proyecto independiente, sin afiliación con Potensic, Blackmagic Design, Instagram ni OpenStreetMap Foundation.
