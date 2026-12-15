"""Pipeline completo: PDF (ou MusicXML) -> MIDI, com callbacks de progresso/log."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Callable, Optional

from config import MidiConfiguration, Score, default_config
from midi_writer import write_midi
from notation_parser import MusicXMLParser
from omr_engines import get_engine

Progress = Callable[[float, str], None]


def _warn_if_not_score(pdf: str, log) -> None:
    """Aviso (não bloqueante): PDF com muito texto e pouca cara de partitura."""
    try:
        import pymupdf
        with pymupdf.open(pdf) as doc:
            words = sum(len(pg.get_text().split()) for pg in doc)
            pages = max(len(doc), 1)
        if words / pages > 150:
            log(f"⚠ Este PDF tem muito texto ({words} palavras em {pages} pág.). Parece uma tabela/apostila, "
                "não uma partitura com pauta e notas — o OMR provavelmente não achará notas.")
    except Exception:
        pass


def convert(input_path: str, output_path: str, engine: str = "auto",
            audiveris_path: Optional[str] = None, cfg: MidiConfiguration = default_config,
            progress: Optional[Progress] = None, log: Optional[Callable[[str], None]] = None,
            on_page: Optional[Callable[[int], None]] = None, keep_dir: Optional[str] = None) -> Score:
    log = log or (lambda m: None)
    prog = progress or (lambda f, m: None)
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {src}")
    ext = src.suffix.lower()
    parser = MusicXMLParser(cfg)

    with tempfile.TemporaryDirectory(prefix="pdf2midi_") as tmp:
        work = Path(keep_dir) if keep_dir else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)

        if ext == ".pdf":
            _warn_if_not_score(str(src), log)
            eng = get_engine(engine, audiveris_path)
            log(f"Motor OMR: {eng.name}")
            prog(0.05, f"Iniciando OMR com {eng.name}…")
            xmls = eng.run(str(src), work, cfg.dpi, log,
                           lambda f, m: prog(0.05 + 0.75 * f, m), on_page)
        elif ext in parser.get_supported_extensions():
            log("Entrada já é MusicXML: pulando OMR.")
            xmls = [src]
        else:
            raise ValueError(f"Formato não suportado: {ext} (use .pdf, .musicxml, .xml ou .mxl)")

        score: Optional[Score] = None
        for i, x in enumerate(xmls):
            prog(0.82 + 0.1 * i / len(xmls), f"Interpretando {x.name}…")
            try:
                s = parser.parse(str(x))
            except Exception as e:
                log(f"⚠ {x.name} ignorado: {e}")
                continue
            log(f"  {x.name}: {len(s.tracks)} parte(s), {s.note_count} nota(s)")
            if score is None:
                score = s
            else:
                score.append(s)
        if score is None or score.note_count == 0:
            raise RuntimeError("Nenhuma nota foi reconhecida. Tente um PDF com maior qualidade "
                               "ou outro motor OMR.")

        prog(0.95, "Gravando MIDI…")
        info = write_midi(score, output_path, cfg)
        log(f"MIDI verificado: {info['tracks']} faixas, {info['note_on']} notas, {info['bytes']} bytes")
        prog(1.0, "Concluído ✔")
        return score
