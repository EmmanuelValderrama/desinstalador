# Desinstalador

Aplicación de escritorio para **Debian 13 (trixie) con GNOME 48** que muestra las
aplicaciones instaladas en tu equipo y permite **seleccionar varias y
desinstalarlas** de una vez desde una interfaz gráfica sencilla (GTK 4 +
libadwaita).

[Repositorio en GitHub](https://github.com/EmmanuelValderrama/desinstalador) ·
[Descargar el .deb](https://github.com/EmmanuelValderrama/desinstalador/releases/latest/download/desinstalador_1.0.0_all.deb)

- Lista las apps instaladas de **APT**, **Flatpak**, **instalaciones locales del
  usuario** (apps en `~/.local/opt`, `~/.local/share`, AppImages, binarios de
  `~/.local/bin`) y **accesos directos web** (PWA de Brave/Chromium).
- Los **juegos de Steam** aparecen solo como información: se desinstalan desde
  Steam.
- Interfaz en español, con búsqueda, filtro por origen, selección múltiple,
  confirmación previa y diálogo de progreso/resultados.
- Incluye su logo (`assets/logo.png` + iconos de 16 a 512 px) y se puede anclar
  al dock de GNOME.

## Requisitos

- Debian 13 con GNOME (GTK 4.18 + libadwaita 1.7), Python 3.13.
- Paquetes del sistema: `python3`, `python3-gi`, `gir1.2-gtk-4.0`,
  `gir1.2-adw-1`, `apt`, `dpkg`, `pkexec` (PolicyKit con agente de GNOME).
- Opcionales: `flatpak` (para apps Flatpak), Pillow (`python3-pil`) solo para
  reemplazar el logo con `scripts/set_logo.py`, `libglib2.0-bin` (`gsettings`)
  para el anclaje al dock.
- Para construir el `.deb` solo hace falta `dpkg-deb` (paquete `dpkg`).

En Debian 13 con GNOME suelen estar instalados; si faltan:

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

## Instalador .deb

El repositorio publica el paquete en
[GitHub Releases](https://github.com/EmmanuelValderrama/desinstalador/releases/latest).
Es un paquete `Architecture: all` que instala la aplicación para todo el
sistema (gestionado por `dpkg`/`apt`).

### Instalar el .deb publicado

```bash
wget https://github.com/EmmanuelValderrama/desinstalador/releases/latest/download/desinstalador_1.0.0_all.deb
sudo apt install ./desinstalador_1.0.0_all.deb
```

También puedes descargarlo desde la página de releases y ejecutar
`sudo apt install ./desinstalador_1.0.0_all.deb` (o
`sudo dpkg -i desinstalador_1.0.0_all.deb` y, si faltan dependencias,
`sudo apt-get install -f`). `apt` resuelve automáticamente las dependencias
desde los repositorios de Debian.

El paquete contiene:

| Ruta | Contenido |
|---|---|
| `/usr/bin/desinstalador` | Enlace simbólico al lanzador de `/usr/lib/desinstalador/bin/desinstalador` |
| `/usr/lib/desinstalador/` | Código de la app (`desinstalador.py`, `app/`), lanzador y `scripts/pin_to_dock.py` |
| `/usr/share/applications/com.emanuel.Desinstalador.desktop` | Entrada del menú de aplicaciones |
| `/usr/share/icons/hicolor/<tamaño>x<tamaño>/apps/com.emanuel.Desinstalador.png` | Logo en 16, 24, 32, 48, 64, 128, 256 y 512 px |
| `/usr/share/doc/desinstalador/` | README, copyright y changelog |

- **Dependencias**: `apt`, `dpkg`, `pkexec`, `python3 (>= 3.10)`, `python3-gi`,
  `gir1.2-gtk-4.0`, `gir1.2-adw-1`. **Recomienda**: `flatpak`.
- **Scripts del paquete**: `postinst` y `postrm` solo refrescan las cachés de
  escritorio e iconos (`update-desktop-database` y `gtk-update-icon-cache`) al
  instalar o retirar el paquete. No arrancan servicios ni tareas en segundo
  plano.
- Tras instalarlo, abre **Desinstalador** desde el menú de aplicaciones. Para
  anclarlo al dock:

  ```bash
  python3 /usr/lib/desinstalador/scripts/pin_to_dock.py
  ```

  (o pulsa con el botón derecho sobre su icono en el dock → «Anclar al dock» /
  «Añadir a favoritos»).
- **Actualizar**: descarga el `.deb` de la nueva versión e instálalo con
  `sudo apt install ./desinstalador_<versión>_all.deb`.
- **Desinstalar el paquete**: `sudo apt remove desinstalador` (o
  `sudo apt purge desinstalador`).

### Construir el .deb tú mismo

```bash
git clone https://github.com/EmmanuelValderrama/desinstalador.git
cd desinstalador
python3 scripts/build_deb.py
sudo apt install ./dist/desinstalador_1.0.0_all.deb
```

`scripts/build_deb.py` no necesita `debhelper`, `fakeroot`, `lintian` ni conexión
a red: prepara el árbol en un directorio temporal, genera `control`, `md5sums`,
`postinst`, `postrm` y construye el paquete con `dpkg-deb --root-owner-group`.
El resultado queda en `dist/desinstalador_1.0.0_all.deb` (carpeta ignorada por
git). Los iconos del paquete se toman de `assets/icons/hicolor/`; si cambias el
logo con `scripts/set_logo.py`, vuelve a ejecutar `build_deb.py` para
actualizarlos.

El `.deb` es una alternativa de instalación en el sistema. Si prefieres no
escribir nada fuera de `$HOME`, usa la instalación de usuario.

## Instalación para el usuario (todo en `$HOME`)

No escribe nada en el sistema:

```bash
git clone https://github.com/EmmanuelValderrama/desinstalador.git
cd desinstalador
python3 scripts/install_user.py
```

Crea o actualiza:

- `~/.local/bin/desinstalador` → enlace simbólico a `bin/desinstalador` del proyecto.
- `~/.local/share/applications/com.emanuel.Desinstalador.desktop` (lanzador del menú de apps).
- `~/.local/share/icons/hicolor/<tamaño>x<tamaño>/apps/com.emanuel.Desinstalador.png` en los 8 tamaños con el logo incluido en `assets/icons/` (solo si aún no tienes un logo PNG instalado; si el proyecto no trajera logo, copia el icono provisional `assets/icon.svg`).
- Actualiza las cachés de aplicaciones e iconos del usuario si las herramientas están disponibles.

`scripts/install_user.py --force` reemplaza un `~/.local/bin/desinstalador`
existente que apunte a otro sitio. El lanzador se puede ejecutar también
directamente:

```bash
bin/desinstalador          # abre la interfaz
bin/desinstalador --list   # lista las aplicaciones detectadas y sale
bin/desinstalador --list --json
bin/desinstalador --version
```

Si tienes instalados a la vez el `.deb` y la versión de usuario, el lanzador de
`~/.local/share/applications` tiene prioridad para tu usuario; elige una sola
forma de instalación para evitar confusiones.

## Uso

1. Abre **Desinstalador** desde el menú de aplicaciones de GNOME (o con
   `~/.local/bin/desinstalador`, o `/usr/bin/desinstalador` si usaste el `.deb`).
2. Busca por nombre/descripción o filtra por origen (Todas / APT / Flatpak /
   Locales / Steam).
3. Marca con la casilla (o pulsando la fila) las apps que quieras quitar.
4. Pulsa **Desinstalar**:
   - Primero se ejecuta una **comprobación previa sin tocar nada** (simulación
     `apt-get -s remove` para APT y validación de rutas para apps locales).
   - Se muestra un resumen de lo que se desinstalará y, si procede, qué
     paquetes adicionales se eliminarán o instalarán para resolver
     dependencias.
   - Al confirmar, se pide la contraseña de administrador mediante el diálogo
     de PolicyKit (`pkexec`) solo si hay pasos que la necesiten (APT o Flatpak
     de sistema). Las apps Flatpak de usuario y las locales no piden contraseña.
   - Un diálogo de progreso muestra el resultado de cada app al terminar.
5. La lista se recarga automáticamente al cerrar el diálogo de resultados.

Atajos: `Ctrl+F` buscar, `Ctrl+R` recargar, `F1` acerca de, `Ctrl+Q` salir.

### Qué hace con cada origen

| Origen | Qué ejecuta | Qué elimina | Qué no toca |
|---|---|---|---|
| **APT** | `pkexec ... apt-get remove -y <paquetes>` | Paquetes indicados y lo que APT resuelva (se avisa antes) | Configuración y datos personales de tus apps; no usa `purge` ni `autoremove` |
| **Flatpak** | `flatpak uninstall -y --noninteractive --user/--system <ids>` | La app Flatpak (sin `--delete-data`) | Tus datos y configuraciones personales de la app |
| **Local (app)** | Borrado directo validado | Carpeta `~/.local/opt/<app>`, carpeta `~/.local/share/<app>` con AppImage, AppImage/ejecutable suelto, lanzadores `.desktop`, enlaces de `~/.local/bin` que apuntan a la instalación e iconos propios sin uso | Cualquier ruta fuera de las ubicaciones permitidas, enlaces que apunten fuera, directorios compartidos del usuario |
| **Local (web)** | Borrado directo validado | Solo el lanzador `.desktop` y su icono | El navegador |
| **Steam** | Nada | Nada (informativo) | — |

## Protecciones de seguridad

- **Paquetes críticos**: la app bloquea la desinstalación si la simulación de
  APT indica que se eliminaría algún componente esencial (GNOME Shell, sesión,
  `gnome-core`, `gnome-control-center`, `nautilus`, `gdm3`, el propio runtime
  Python/GTK/libadwaita de Desinstalador, `apt`, `dpkg`, `systemd`, `pkexec`,
  etc.). El bloqueo se calcula por paquete para indicar exactamente qué app es
  la problemática y se puede desmarcar para seguir con el resto.
- **Apps no desinstalables**: se muestran con candado y casilla desactivada.
- **Simulación previa obligatoria** antes de ejecutar: si un paquete ya no está
  instalado o APT da un error, no se ejecuta nada.
- **Cancelar la autenticación** (código 126/127 de `pkexec`) detiene los pasos
  restantes.
- **Rutas locales**: se rechazan rutas relativas, no normalizadas, fuera de
  `$HOME`, enlaces simbólicos como raíz, directorios compartidos
  (`~/.local/share`, `Trash`, `flatpak`, `applications`…) y lanzadores ajenos a
  `~/.local/share/applications`. Al borrar una carpeta no se siguen enlaces
  simbólicos internos.
- **Verificación posterior**: tras APT, `dpkg-query` confirma que el paquete ya
  no está instalado; tras Flatpak, `flatpak info`.

## Actualizaciones de Debian: no interfiere

Requisito explícito: *que no pase nada cuando Debian se actualice*. Por eso:

- **Sin demonios, servicios ni tareas en segundo plano**: la app solo actúa
  cuando la abres, pulsas «Desinstalar» y confirmas. No registra unidades de
  systemd, *timers*, tareas programadas, entradas de autoarranque ni *hooks* de
  APT/dpkg.
- **No modifica APT**: no toca fuentes, prioridades, preferencias ni
  configuración de APT/dpkg, y no desinstala nada automáticamente.
- **No mantiene caché persistente**: cada vez que se abre o se recarga, consulta
  el estado real de dpkg/Flatpak y de `~/.local/share/applications`.
- **Respeta los bloqueos de APT/dpkg**: si hay una actualización o gestor de
  paquetes en uso, apt falla y la app muestra un mensaje claro («Hay otra
  actualización o gestor de paquetes en uso…»); nunca fuerza ni elimina
  archivos de bloqueo.
- **Instalación de usuario**: vive solo en `~/.local` y en esta carpeta del
  usuario; un `apt full-upgrade`/`dist-upgrade` de Debian no la elimina ni la
  modifica.
- **Paquete .deb (opcional)**: sus archivos están bajo `/usr` y los gestiona
  `dpkg` (se actualizan o retiran con `apt`); tampoco registra demonios, hooks
  ni autoarranque. Sus únicos scripts (`postinst`/`postrm`) refrescan las
  cachés de escritorio e iconos al instalar o retirar el paquete. Las
  actualizaciones de Debian no borran archivos ajenos a los paquetes oficiales,
  así que Desinstalador permanece instalado.
- La lista de protección incluye los componentes clave de GNOME,
  Python/GTK/libadwaita y la gestión de paquetes: si una actualización renombra
  un paquete, la simulación previa sigue bloqueando las cascadas peligrosas.
  Si en el futuro faltara una dependencia (por ejemplo GTK o libadwaita), el
  lanzador avisa con un mensaje claro en lugar de fallar en silencio.
- La app **no se desinstala a sí misma** (se excluye de la lista de locales) y
  no aparece como paquete del sistema.

## Logo y anclaje al dock

El repositorio ya incluye el logo de la aplicación:

- `assets/logo.png`: copia maestra cuadrada de 512×512.
- `assets/icons/hicolor/<tamaño>x<tamaño>/apps/com.emanuel.Desinstalador.png`:
  iconos de 16, 24, 32, 48, 64, 128, 256 y 512 px que usan tanto la instalación
  de usuario como `scripts/build_deb.py`.

Para **cambiar el logo** (PNG, JPEG, WebP, GIF, BMP, ICO o SVG; también acepta
una URL `http(s)`):

```bash
python3 scripts/set_logo.py /ruta/al/logo.png
# o también: python3 scripts/set_logo.py https://…/logo.png
```

Genera el icono en los 8 tamaños dentro de
`~/.local/share/icons/hicolor/<tamaño>x<tamaño>/apps/com.emanuel.Desinstalador.png`,
retira el icono provisional SVG, guarda la copia maestra en `assets/logo.png`,
actualiza `assets/icons/` para el `.deb` y refresca la caché de iconos del
usuario. Si el logo no es cuadrado se centra en un lienzo transparente sin
deformarlo. Después, si usas el `.deb`, reconstruye e instala el paquete.

Para **anclar la app al dock de GNOME** (y Dash to Dock):

```bash
python3 scripts/pin_to_dock.py
# con el .deb instalado:
python3 /usr/lib/desinstalador/scripts/pin_to_dock.py
```

Añade `com.emanuel.Desinstalador.desktop` al final de
`org.gnome.shell favorite-apps` si no está ya; busca el lanzador en las
carpetas de aplicaciones del usuario y del sistema, es idempotente y verifica el
resultado. También puedes usar el menú contextual del icono en el dock.

## Desinstalar la propia aplicación

- **Si instalaste el `.deb`**:

  ```bash
  sudo apt remove desinstalador
  ```

  y quita `'com.emanuel.Desinstalador.desktop'` de los favoritos de GNOME si
  estaba anclada.

- **Si usaste la instalación de usuario** (no hay desinstalador automático; al
  estar todo en `$HOME` basta con quitar los archivos creados):

  ```bash
  rm -f ~/.local/bin/desinstalador
  rm -f ~/.local/share/applications/com.emanuel.Desinstalador.desktop
  rm -f ~/.local/share/icons/hicolor/*/apps/com.emanuel.Desinstalador.png
  rm -f ~/.local/share/icons/hicolor/scalable/apps/com.emanuel.Desinstalador.svg
  update-desktop-database ~/.local/share/applications
  ```

  Quita `'com.emanuel.Desinstalador.desktop'` de la lista de favoritos
  (`gsettings get org.gnome.shell favorite-apps` para consultarla), además de
  borrar esta carpeta si ya no la quieres.

## Estructura del proyecto

```
desinstalador/
├── desinstalador.py         # punto de entrada (GUI, --list [--json], --version)
├── bin/desinstalador        # lanzador sh (resuelve enlaces, comprueba Python/GTK)
├── app/
│   ├── models.py            # AppItem y constantes de orígenes
│   ├── util.py              # ejecución de comandos, tamaños, validaciones
│   ├── desktop_entry.py     # lector de archivos .desktop
│   ├── apt_backend.py       # escaneo APT, simulación y desinstalación
│   ├── flatpak_backend.py   # escaneo y desinstalación Flatpak
│   ├── local_backend.py     # apps locales, web y Steam; borrado seguro
│   ├── catalog.py           # catálogo unificado
│   ├── operations.py        # comprobación previa y orquestación
│   └── ui.py                # interfaz GTK 4 + libadwaita
├── assets/
│   ├── icon.svg             # icono provisional de respaldo
│   ├── logo.png             # logo maestro 512×512
│   └── icons/hicolor/…      # iconos 16–512 px para install_user y el .deb
├── scripts/
│   ├── install_user.py      # lanzador de usuario, .desktop e iconos
│   ├── set_logo.py          # instala/reemplaza el logo y actualiza assets/
│   ├── pin_to_dock.py       # ancla la app al dock de GNOME
│   └── build_deb.py         # construye dist/desinstalador_<versión>_all.deb
├── tests/                   # pruebas unitarias (unittest, sin tocar el sistema)
├── README.md
└── .gitignore               # ignora __pycache__, *.pyc y dist/
```

## Pruebas

```bash
python3 -m unittest discover -s tests -v   # 126 pruebas unitarias, ~1.3 s
python3 desinstalador.py --list            # escaneo real de solo lectura
python3 scripts/build_deb.py               # genera dist/desinstalador_1.0.0_all.deb
```

Las pruebas unitarias usan un `$HOME` falso temporal para el backend local y
simulan APT/Flatpak: **no desinstalan ni modifican nada del sistema real**.
`tests/test_deb.py` construye el `.deb` en un directorio temporal con
`dpkg-deb`, extrae su contenido y verifica metadatos de `control`, `md5sums`,
permisos, ausencia de `__pycache__`, validez del `.desktop` con
`desktop-file-validate` y que el lanzador extraído responde `--version`
(se omite solo si `dpkg-deb` no está instalado).

La verificación de la interfaz se hizo con una prueba de humo externa que abre
la ventana real, comprueba carga, búsqueda, filtros, selección, bloqueo de apps
protegidas, vista previa real de APT (solo `apt-get -s remove`) y el diálogo de
confirmación cancelándolo; impide cualquier ejecución real de desinstalación.
