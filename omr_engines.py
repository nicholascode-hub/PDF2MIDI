"""Motores de OMR (Optical Music Recognition): PDF -> MusicXML.

OMR confiável não existe em Python puro; este módulo orquestra motores reais:
  * Audiveris (Java, lê PDF direto)  - https://github.com/Audiveris/audiveris
  * homr  (pip install homr)         - deep learning, trabalha com imagens
  * oemer (pip install oemer)        - deep learning, trabalha com imagens
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, List, Optional

Log = Callable[[str], None]
Report = Callable[[float, str], None]
OnPage = Callable[[int], None]


def _script(name: str) -> Optional[str]:
    """Acha um executável instalado via pip, mesmo que Scripts/ não esteja no PATH (Windows)."""
    found = shutil.which(name)
    if found:
        return found
    base = Path(sys.executable).parent
    for d in (base / "Scripts", base, base.parent / "bin"):
        for ext in (".exe", ""):
            if (d / (name + ext)).is_file():
                return str(d / (name + ext))
    return None


def install_engine(name: str, log: Log) -> None:
    """Instala homr/oemer via pip no mesmo Python que está rodando o programa."""
    if name not in ("homr", "oemer"):
        raise ValueError("Só homr e oemer podem ser instalados automaticamente.")
    log(f"Instalando {name} (pode demorar vários minutos e baixar centenas de MB)…")
    _run([sys.executable, "-m", "pip", "install", "--upgrade", name], log)
    importlib.invalidate_caches()
    log(f"✔ {name} instalado.")


class EngineNotAvailable(RuntimeError):
    pass


INSTALL_HELP = (
    "Nenhum motor de OMR encontrado. Instale UM destes:\n"
    "  • Audiveris (recomendado p/ PDF): https://github.com/Audiveris/audiveris/releases\n"
    "    (depois informe o caminho no campo 'Audiveris' ou na variável AUDIVERIS_PATH)\n"
    "  • homr:  pip install homr   (ou clique em 'Instalar homr' na janela)\n"
    "  • oemer: pip install oemer"
)


def pdf_to_images(pdf: str, outdir: Path, dpi: int, log: Log, on_page: Optional[OnPage] = None) -> List[Path]:
    try:
        import pymupdf as fitz  # PyMuPDF
    except ImportError as e:
        raise EngineNotAvailable("PyMuPDF ausente. Execute: pip install pymupdf") from e
    outdir.mkdir(parents=True, exist_ok=True)
    paths = []
    with fitz.open(pdf) as doc:
        for i, page in enumerate(doc):
            if on_page:
                on_page(i)
            pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False)
            p = outdir / f"page_{i + 1:03d}.png"
            pix.save(str(p))
            log(f"Página {i + 1}/{len(doc)} rasterizada ({pix.width}x{pix.height}px)")
            paths.append(p)
    return paths


def _run(cmd: List[str], log: Log, cwd: Optional[str] = None) -> None:
    log("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", cwd=cwd)
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.strip():
            log("  " + line.rstrip())
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"'{Path(cmd[0]).name}' terminou com erro (código {rc}).")


def _collect(directory: Path) -> List[Path]:
    found = [p for p in directory.rglob("*") if p.suffix.lower() in (".mxl", ".musicxml", ".xml")]
    return sorted(found)


class OMREngine(ABC):
    name = ""

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def run(self, pdf: str, workdir: Path, dpi: int, log: Log, report: Report,
            on_page: Optional[OnPage] = None) -> List[Path]:
        """Retorna a lista (ordenada) de arquivos MusicXML gerados."""


class AudiverisEngine(OMREngine):
    name = "audiveris"

    def __init__(self, path: Optional[str] = None):
        self.path = path or self.find()

    @staticmethod
    def find() -> Optional[str]:
        env = os.environ.get("AUDIVERIS_PATH")
        cands = [env] if env else []
        cands += [shutil.which("Audiveris"), shutil.which("audiveris"),
                  r"C:\Program Files\Audiveris\Audiveris.exe",
                  "/Applications/Audiveris.app/Contents/MacOS/Audiveris",
                  "/opt/audiveris/bin/Audiveris", "/opt/audiveris/bin/audiveris"]
        return next((c for c in cands if c and Path(c).exists()), None)

    def available(self) -> bool:
        return bool(self.path and Path(self.path).exists())

    def run(self, pdf, workdir, dpi, log, report, on_page=None):
        out = workdir / "audiveris"
        out.mkdir(parents=True, exist_ok=True)
        report(0.1, "Audiveris: reconhecendo partitura (pode levar alguns minutos)…")
        _run([self.path, "-batch", "-export", "-output", str(out), str(pdf)], log)
        files = _collect(out)
        if not files:
            raise RuntimeError("Audiveris não gerou MusicXML. Verifique se o PDF é uma partitura "
                               "nítida (não foto torta) e veja o log acima.")
        report(1.0, f"Audiveris gerou {len(files)} arquivo(s) MusicXML")
        return files


class _ImageEngine(OMREngine):
    def _cmd(self, image: Path, outdir: Path) -> List[str]:
        raise NotImplementedError

    def run(self, pdf, workdir, dpi, log, report, on_page=None):
        imgs = pdf_to_images(pdf, workdir / "pages", dpi, log, on_page)
        results = []
        for i, img in enumerate(imgs):
            if on_page:
                on_page(i)
            report(i / len(imgs), f"{self.name}: página {i + 1}/{len(imgs)}…")
            out = workdir / f"{self.name}_{i + 1:03d}"
            out.mkdir(exist_ok=True)
            try:
                _run(self._cmd(img, out), log, cwd=str(out))
            except RuntimeError as e:
                log(f"⚠ Página {i + 1} ignorada: {e}")
                continue
            files = _collect(out)
            if not files:  # homr grava ao lado da imagem
                files = [f for f in _collect(img.parent) if f.stem.startswith(img.stem)]
            if files:
                results.append(files[0])
            else:
                log(f"⚠ Página {i + 1}: nenhum MusicXML produzido")
        if not results:
            raise RuntimeError(f"{self.name} não reconheceu nenhuma página.")
        report(1.0, f"{self.name}: {len(results)} página(s) reconhecida(s)")
        return results


class HomrEngine(_ImageEngine):
    name = "homr"

    def available(self):
        return bool(_script("homr") or importlib.util.find_spec("homr"))

    def _cmd(self, image, outdir):
        exe = _script("homr")
        return [exe, str(image)] if exe else [sys.executable, "-m", "homr.main", str(image)]


class OemerEngine(_ImageEngine):
    name = "oemer"

    def available(self):
        return bool(_script("oemer"))

    def _cmd(self, image, outdir):
        return [_script("oemer"), str(image), "-o", str(outdir)]


def get_engine(name: str = "auto", audiveris_path: Optional[str] = None) -> OMREngine:
    engines = {"audiveris": AudiverisEngine(audiveris_path), "homr": HomrEngine(), "oemer": OemerEngine()}
    if name != "auto":
        if name not in engines:
            raise ValueError(f"Motor desconhecido: {name}")
        if not engines[name].available():
            raise EngineNotAvailable(f"Motor '{name}' não está disponível.\n\n" + INSTALL_HELP)
        return engines[name]
    for eng in engines.values():
        if eng.available():
            return eng
    raise EngineNotAvailable(INSTALL_HELP)


def available_engines(audiveris_path: Optional[str] = None) -> List[str]:
    return [n for n, e in {"audiveris": AudiverisEngine(audiveris_path), "homr": HomrEngine(),
                           "oemer": OemerEngine()}.items() if e.available()]
