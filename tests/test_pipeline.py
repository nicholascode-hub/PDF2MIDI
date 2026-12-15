import os, sys, tempfile, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from midi_writer import encode_vlq, read_summary
from pipeline import convert
from notation_parser import parse_musicxml

XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1"><work><work-title>Teste</work-title></work>
<part-list><score-part id="P1"><part-name>Piano</part-name><midi-instrument id="i1"><midi-program>1</midi-program></midi-instrument></score-part>
<score-part id="P2"><part-name>Baixo</part-name><midi-instrument id="i2"><midi-program>33</midi-program></midi-instrument></score-part></part-list>
<part id="P1">
<measure number="1"><attributes><divisions>2</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
<direction><direction-type><dynamics><mf/></dynamics></direction-type><sound tempo="90"/></direction>
<barline location="left"><repeat direction="forward"/></barline>
<note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration></note>
<note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration></note>
<note><rest/><duration>2</duration></note>
<note><pitch><step>G</step><alter>1</alter><octave>4</octave></pitch><duration>4</duration><tie type="start"/></note></measure>
<measure number="2"><note><pitch><step>G</step><alter>1</alter><octave>4</octave></pitch><duration>8</duration><tie type="stop"/></note>
<barline location="right"><repeat direction="backward"/></barline></measure>
</part>
<part id="P2"><measure number="1"><attributes><divisions>1</divisions></attributes>
<note><pitch><step>C</step><octave>2</octave></pitch><duration>4</duration></note></measure>
<measure number="2"><note><pitch><step>G</step><octave>2</octave></pitch><duration>4</duration></note></measure></part>
</score-partwise>"""


def test_vlq():
    assert encode_vlq(0) == b"\x00" and encode_vlq(127) == b"\x7f"
    assert encode_vlq(128) == b"\x81\x00" and encode_vlq(0x3FFF) == b"\xff\x7f"


def test_musicxml_to_midi(tmp_path):
    src = tmp_path / "t.musicxml"; src.write_text(XML, encoding="utf-8")
    s = parse_musicxml(str(src))
    assert s.title == "Teste" and len(s.tracks) == 2
    assert s.tempos[0] == (0, 90.0)
    piano = s.tracks[0]
    ons = [(e.tick, e.note) for e in piano.events if e.is_on]
    # repetição: 2 compassos x 2 passadas; C4+E4+G#4 (ligada) = 3 notas por passada de 1º compasso
    assert len(ons) == 6
    gs = [e for e in piano.events if e.note == 68]
    # G#4 ligada: 2 semínimas (cp.1) + 4 (cp.2) = uma nota só, 960→3840
    assert gs[0].tick == 960 and gs[1].tick == 3840
    assert s.tracks[1].program == 32 and s.tracks[1].channel == 1
    out = tmp_path / "t.mid"
    info = convert(str(src), str(out))
    assert info.note_count == 6 + 4
    r = read_summary(str(out))
    assert r["format"] == 1 and r["tracks"] == 3 and r["note_on"] == r["note_off"] == 10


def test_mxl(tmp_path):
    p = tmp_path / "a.mxl"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="s.xml"/></rootfiles></container>')
        z.writestr("s.xml", XML)
    assert parse_musicxml(str(p)).note_count == 10


def test_pdf_without_engine_gives_helpful_error(tmp_path, monkeypatch):
    import pymupdf as fitz
    pdf = tmp_path / "x.pdf"
    d = fitz.open(); d.new_page(); d.save(str(pdf))
    monkeypatch.setattr("shutil.which", lambda *_: None)
    monkeypatch.setenv("AUDIVERIS_PATH", "")
    import omr_engines
    monkeypatch.setattr(omr_engines.importlib.util, "find_spec", lambda *_: None)
    with pytest.raises(Exception) as e:
        convert(str(pdf), str(tmp_path / "o.mid"))
    assert "OMR" in str(e.value)
    imgs = omr_engines.pdf_to_images(str(pdf), tmp_path / "im", 100, lambda m: None)
    assert len(imgs) == 1 and imgs[0].exists()
