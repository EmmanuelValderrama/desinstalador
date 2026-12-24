#!/usr/bin/env python3
"""Instala el logo elegido por el usuario como icono de «Desinstalador».

Uso:
    python3 scripts/set_logo.py RUTA_O_URL_DE_LA_IMAGEN

Formatos admitidos: PNG, JPEG, WebP, GIF, BMP, ICO y SVG.
Genera el icono en varios tamaños dentro de ~/.local/share/icons/hicolor,
retira el icono provisional y guarda una copia maestra en assets/logo.png.
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from app import APP_ID, APP_VERSION  # noqa: E402

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
MASTER_SIZE = 512
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
_SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico", ".svg")


class LogoError(RuntimeError):
    """Error al cargar o convertir el logo."""


def _load_svg(path: Path) -> "Image.Image":
    """Rasteriza un SVG a alta resolución usando GdkPixbuf (librsvg)."""
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except Exception as exc:  # noqa: BLE001
        raise LogoError(
            "No se pudo cargar el SVG porque falta el soporte GdkPixbuf/librsvg. "
            "Prueba a convertir el logo a PNG e inténtalo de nuevo."
        ) from exc

    from PIL import Image

    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 1024, 1024, True)
        ok, data = pixbuf.save_to_bufferv("png", [], [])
    except Exception as exc:  # noqa: BLE001
        raise LogoError(f"No se pudo leer el SVG: {exc}") from exc
    if not ok or not data:
        raise LogoError("No se pudo convertir el SVG a imagen.")
    return Image.open(io.BytesIO(bytes(data))).convert("RGBA")


def load_image(source: Path) -> "Image.Image":
    """Carga una imagen local (PNG/JPEG/WebP/…/SVG) como RGBA."""
    try:
        from PIL import Image, UnidentifiedImageError
    except Exception as exc:  # noqa: BLE001
        raise LogoError("Se necesita Pillow (python3-pil) para convertir el logo.") from exc

    path = Path(source).expanduser()
    if not path.is_file():
        raise LogoError(f"No existe el archivo de imagen: {path}")
    suffix = path.suffix.lower()
    if suffix == ".svg":
        return _load_svg(path)
    try:
        with Image.open(path) as img:
            img.load()
            return img.convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise LogoError(f"No se pudo leer la imagen «{path.name}»: {exc}") from exc


def make_square_master(img: "Image.Image", size: int = MASTER_SIZE) -> "Image.Image":
    """Centra la imagen en un lienzo cuadrado transparente (sin deformarla) y lo escala."""
    from PIL import Image

    image = img.convert("RGBA")
    width, height = image.size
    if width <= 0 or height <= 0:
        raise LogoError("La imagen no tiene un tamaño válido.")
    side = max(width, height)
    if width != height:
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(image, ((side - width) // 2, (side - height) // 2), image)
        image = canvas
    if image.size != (size, size):
        image = image.resize((size, size), Image.Resampling.LANCZOS)
    return image


def icons_dir_for(home: Path) -> Path:
    return home / ".local" / "share" / "icons"


def write_icon_set(master: "Image.Image", icons_root: Path) -> list[Path]:
    """Escribe el icono en todos los tamaños bajo `icons_root/hicolor/<N>x<N>/apps/`."""
    from PIL import Image

    written: list[Path] = []
    for size in ICON_SIZES:
        target_dir = icons_root / "hicolor" / f"{size}x{size}" / "apps"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{APP_ID}.png"
        resized = master if master.size == (size, size) else master.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(target, format="PNG", optimize=True)
        written.append(target)
    return written


def write_icons(master: "Image.Image", home: Path) -> list[Path]:
    """Escribe el icono del usuario en todos los tamaños y elimina el icono provisional SVG."""
    icons_root = icons_dir_for(home)
    written = write_icon_set(master, icons_root)

    placeholder = icons_root / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
    if placeholder.is_file() or placeholder.is_symlink():
        try:
            placeholder.unlink()
        except OSError as exc:
            print(f"Aviso: no se pudo retirar el icono provisional {placeholder}: {exc}", file=sys.stderr)

    cache_tool = shutil.which("gtk-update-icon-cache")
    if cache_tool:
        try:
            subprocess.run(
                [cache_tool, "-f", "-t", str(icons_root / "hicolor")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    return written


def install_logo(
    source: Path, home: str | Path, *, project_dir: str | Path = PROJECT_DIR
) -> tuple[list[Path], Path]:
    """Convierte `source`, escribe los iconos del usuario y devuelve (iconos, maestro)."""
    home_path = Path(home).expanduser().resolve()
    project = Path(project_dir).expanduser().resolve()
    img = load_image(source)
    if max(img.size) < 128:
        print(
            f"Aviso: la imagen original es pequeña ({img.size[0]}×{img.size[1]}); "
            "para mejores resultados usa al menos 256×256 píxeles.",
            file=sys.stderr,
        )
    master = make_square_master(img)

    assets = project / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    master_path = assets / "logo.png"
    master.save(master_path, format="PNG", optimize=True)

    # Copia para el empaquetado .deb (scripts/build_deb.py usa estos iconos).
    write_icon_set(master, assets / "icons")

    written = write_icons(master, home_path)
    return written, master_path


def _download(url: str, directory: Path) -> Path:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise LogoError("Solo se admiten direcciones http:// o https:// (o una ruta de archivo local).")
    request = urllib.request.Request(url, headers={"User-Agent": f"Desinstalador/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(MAX_DOWNLOAD_BYTES + 1)
            content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    except Exception as exc:  # noqa: BLE001
        raise LogoError(f"No se pudo descargar la imagen: {exc}") from exc
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise LogoError("La imagen descargada supera los 20 MB permitidos.")
    if not data:
        raise LogoError("La URL devolvió una respuesta vacía.")
    extension = {
        "image/png": ".png",
        "image/jpeg": ".jpg",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/bmp": ".bmp",
        "image/x-icon": ".ico",
        "image/svg+xml": ".svg",
    }.get(content_type) or (os.path.splitext(parsed.path)[1].lower() or ".img")
    if extension not in _SUPPORTED_EXTENSIONS and extension != ".img":
        extension = ".img"
    target = directory / f"descarga{extension}"
    target.write_bytes(data)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Instala el logo elegido como icono de la aplicación Desinstalador."
    )
    parser.add_argument("image", help="ruta de archivo o URL (http/https) de la imagen del logo")
    parser.add_argument(
        "--home",
        default=None,
        help="directorio personal alternativo (solo para pruebas)",
    )
    args = parser.parse_args(argv)

    home = Path(args.home).expanduser() if args.home else Path.home()
    source = args.image.strip()
    try:
        if source.startswith(("http://", "https://")):
            with tempfile.TemporaryDirectory(prefix="desinstalador-logo-") as tmp:
                downloaded = _download(source, Path(tmp))
                written, master_path = install_logo(downloaded, home)
        else:
            written, master_path = install_logo(Path(source).expanduser(), home)
    except LogoError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error al escribir el icono: {exc}", file=sys.stderr)
        return 1

    home_path = Path(home).expanduser().resolve()
    print(f"Logo instalado en {len(written)} tamaños:")
    for path in written:
        shown = str(path).replace(str(home_path), "~", 1)
        print(f"  - {shown}")
    try:
        shown_master = str(master_path).replace(str(PROJECT_DIR), ".", 1)
    except Exception:  # noqa: BLE001
        shown_master = str(master_path)
    print(f"Copia maestra guardada en: {shown_master}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
