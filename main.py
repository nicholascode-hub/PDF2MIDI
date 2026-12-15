"""Uso:
    python main.py                       -> abre a interface gráfica
    python main.py partitura.pdf -o saida.mid [--engine audiveris|homr|oemer|auto]
"""
import argparse
import sys


def cli(argv):
    from config import MidiConfiguration
    from pipeline import convert
    ap = argparse.ArgumentParser(description="Converte partitura (PDF/MusicXML) em MIDI")
    ap.add_argument("input")
    ap.add_argument("-o", "--output")
    ap.add_argument("--engine", default="auto", choices=["auto", "audiveris", "homr", "oemer"])
    ap.add_argument("--audiveris", help="caminho do executável do Audiveris")
    ap.add_argument("--dpi", type=int, default=300)
    a = ap.parse_args(argv)
    out = a.output or a.input.rsplit(".", 1)[0] + ".mid"
    try:
        convert(a.input, out, a.engine, a.audiveris, MidiConfiguration(dpi=a.dpi),
                progress=lambda f, m: print(f"[{f * 100:3.0f}%] {m}"), log=print)
    except Exception as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 1
    print(f"OK -> {out}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(cli(sys.argv[1:]))
    from gui import main
    main()
