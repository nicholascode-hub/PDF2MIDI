"""Parser de MusicXML (.musicxml / .xml / .mxl) -> Score, usando apenas a biblioteca padrão.

Suporta: múltiplas partes, acordes, pausas, ligaduras de prolongamento, backup/forward (vozes),
mudanças de andamento e compasso, dinâmicas (pp..ff), instrumentos transpositores,
programa GM, repetições (ritornelos) e casas 1/2.
Não suporta (ainda): D.C./D.S./Coda, ornamentos, notas de ornamento (grace) e percussão não-afinada.
"""
from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from config import MidiConfiguration, MusicTrack, NoteEvent, Score, default_config

STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
DYN = {"pppp": 20, "ppp": 32, "pp": 44, "p": 58, "mp": 72, "mf": 88, "f": 102, "ff": 116,
       "fff": 124, "ffff": 127, "sf": 110, "sfz": 110, "sffz": 120, "fp": 100, "rfz": 110}
UNIT = {"whole": 4, "half": 2, "quarter": 1, "eighth": .5, "16th": .25, "32nd": .125}


class NotationParser(ABC):
    @abstractmethod
    def get_supported_extensions(self) -> List[str]: ...
    @abstractmethod
    def validate_input(self, file_path: str) -> bool: ...
    @abstractmethod
    def parse(self, file_path: str) -> Score: ...


@dataclass
class _Note:
    start: int
    end: int
    pitch: int
    vel: int
    key: tuple
    tie_start: bool = False
    tie_stop: bool = False


@dataclass
class _Measure:
    notes: List[_Note] = field(default_factory=list)
    length: int = 0
    tempos: List[Tuple[int, float]] = field(default_factory=list)
    time_sig: Optional[Tuple[int, int]] = None
    fwd: bool = False
    bwd: bool = False
    times: int = 2
    endings: Optional[Set[int]] = None


def load_musicxml_root(path: str) -> ET.Element:
    p = Path(path)
    if p.suffix.lower() == ".mxl":
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            inner = None
            if "META-INF/container.xml" in names:
                rf = ET.fromstring(z.read("META-INF/container.xml")).find(".//{*}rootfile")
                inner = rf.get("full-path") if rf is not None else None
            if not inner:
                inner = next((n for n in names if not n.startswith("META-INF")
                              and n.lower().endswith((".xml", ".musicxml"))), None)
            if not inner:
                raise ValueError("Nenhum MusicXML dentro do .mxl")
            root = ET.fromstring(z.read(inner))
    else:
        root = ET.parse(p).getroot()
    for el in root.iter():                       # remove namespaces, se houver
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    if root.tag == "score-timewise":
        raise ValueError("MusicXML 'score-timewise' não é suportado (use partwise).")
    if root.tag != "score-partwise":
        raise ValueError(f"Arquivo não é MusicXML válido (raiz <{root.tag}>)")
    return root


class MusicXMLParser(NotationParser):
    def __init__(self, cfg: MidiConfiguration = default_config):
        self.cfg = cfg

    def get_supported_extensions(self) -> List[str]:
        return [".xml", ".musicxml", ".mxl"]

    def validate_input(self, file_path: str) -> bool:
        if not Path(file_path).exists():
            raise FileNotFoundError(f"Arquivo não encontrado: {file_path}")
        if Path(file_path).suffix.lower() not in self.get_supported_extensions():
            raise ValueError(f"Formato não suportado: {Path(file_path).suffix}")
        return True

    # ------------------------------------------------------------------
    def parse(self, file_path: str) -> Score:
        self.validate_input(file_path)
        root = load_musicxml_root(file_path)
        title = (root.findtext("work/work-title") or root.findtext("movement-title")
                 or Path(file_path).stem)

        info: Dict[str, Tuple[str, int]] = {}
        for sp in root.findall("part-list/score-part"):
            prog = sp.findtext("midi-instrument/midi-program")
            info[sp.get("id")] = (sp.findtext("part-name") or sp.get("id"),
                                  max(0, min(127, int(prog) - 1)) if prog and prog.strip().isdigit() else 0)

        parts = root.findall("part")
        if not parts:
            raise ValueError("MusicXML sem nenhuma <part>")
        data = [self._parse_part(p) for p in parts]
        n = max(len(d) for d in data)

        lengths = [max((d[i].length for d in data if i < len(d)), default=0) for i in range(n)]
        flags = []
        for i in range(n):
            ms = [d[i] for d in data if i < len(d)]
            flags.append(_Measure(
                fwd=any(m.fwd for m in ms), bwd=any(m.bwd for m in ms),
                times=next((m.times for m in ms if m.bwd), 2),
                endings=next((m.endings for m in ms if m.endings), None)))
        seq = self._expand_repeats(flags)

        starts, t = [], 0
        for i in seq:
            starts.append(t)
            t += lengths[i]

        score = Score(title=title, ppq=self.cfg.ppq, length_ticks=t)
        tempos: Dict[int, float] = {}
        last_sig = None
        for pos, i in enumerate(seq):
            for d in data:
                if i < len(d):
                    for rel, bpm in d[i].tempos:
                        tempos[starts[pos] + rel] = bpm
            sig = next((d[i].time_sig for d in data if i < len(d) and d[i].time_sig), None)
            if sig and sig != last_sig:
                score.time_signatures.append((starts[pos], *sig))
                last_sig = sig
        score.tempos = sorted(tempos.items())

        channel = 0
        for pi, (part, d) in enumerate(zip(parts, data)):
            if channel == 9:
                channel = 10
            name, program = info.get(part.get("id"), (f"Parte {pi + 1}", 0))
            notes: List[_Note] = []
            for pos, i in enumerate(seq):
                if i < len(d):
                    for nt in d[i].notes:
                        notes.append(_Note(starts[pos] + nt.start, starts[pos] + nt.end, nt.pitch,
                                           nt.vel, nt.key, nt.tie_start, nt.tie_stop))
            track = MusicTrack(name=name, channel=channel % 16 if channel < 16 else 0, program=program)
            for nt in self._merge_ties(notes):
                if nt.end > nt.start and 0 <= nt.pitch <= 127:
                    track.events.append(NoteEvent(nt.start, nt.pitch, nt.vel, True, track.channel))
                    track.events.append(NoteEvent(nt.end, nt.pitch, 0, False, track.channel))
            track.events.sort(key=lambda e: (e.tick, e.is_on))   # off antes de on
            score.tracks.append(track)
            channel += 1
        return score

    # ------------------------------------------------------------------
    def _parse_part(self, part: ET.Element) -> List[_Measure]:
        ppq = self.cfg.ppq
        div, vel, transpose = 1, self.cfg.default_velocity, 0
        ending_state: Optional[Set[int]] = None
        out: List[_Measure] = []

        for m in part.findall("measure"):
            md = _Measure()
            pos = maxpos = last_start = 0
            close_ending = False

            def tk(x: int) -> int:
                return round(x * ppq / div)

            for el in m:
                tag = el.tag
                if tag == "attributes":
                    dv = el.findtext("divisions")
                    if dv and float(dv) > 0:
                        div = int(float(dv))
                    tm = el.find("time")
                    if tm is not None:
                        try:
                            num = sum(int(x) for x in tm.findtext("beats", "").split("+"))
                            den = int(tm.findtext("beat-type", ""))
                            if num > 0 and den in (1, 2, 4, 8, 16, 32):
                                md.time_sig = (num, den)
                        except ValueError:
                            pass
                    tr = el.find("transpose")
                    if tr is not None:
                        transpose = (int(float(tr.findtext("chromatic", "0")))
                                     + 12 * int(float(tr.findtext("octave-change", "0"))))
                elif tag == "direction":
                    bpm = None
                    snd = el.find("sound")
                    if snd is not None and snd.get("tempo"):
                        bpm = float(snd.get("tempo"))
                    else:
                        met = el.find("direction-type/metronome")
                        if met is not None:
                            mm = re.search(r"\d+(\.\d+)?", met.findtext("per-minute") or "")
                            unit = UNIT.get(met.findtext("beat-unit") or "")
                            if mm and unit:
                                bpm = float(mm.group()) * unit * (1.5 if met.find("beat-unit-dot") is not None else 1)
                    if bpm and bpm > 0:
                        md.tempos.append((tk(pos), bpm))
                    dyn = el.find("direction-type/dynamics")
                    if dyn is not None:
                        for c in dyn:
                            if c.tag in DYN:
                                vel = DYN[c.tag]
                    if snd is not None and snd.get("dynamics"):
                        vel = max(1, min(127, round(float(snd.get("dynamics")) * 0.9)))
                elif tag == "sound" and el.get("tempo"):
                    md.tempos.append((tk(pos), float(el.get("tempo"))))
                elif tag == "barline":
                    rep = el.find("repeat")
                    if rep is not None:
                        if rep.get("direction") == "forward":
                            md.fwd = True
                        elif rep.get("direction") == "backward":
                            md.bwd = True
                            md.times = int(rep.get("times", "2"))
                    end = el.find("ending")
                    if end is not None:
                        if end.get("type") == "start":
                            ending_state = {int(x) for x in re.findall(r"\d+", end.get("number", ""))}
                        else:
                            close_ending = True
                elif tag == "backup":
                    pos -= int(float(el.findtext("duration", "0")))
                elif tag == "forward":
                    pos += int(float(el.findtext("duration", "0")))
                elif tag == "note" and el.find("grace") is None:
                    dur = int(float(el.findtext("duration") or 0))
                    if el.find("chord") is not None:
                        s = last_start
                    else:
                        s, last_start = pos, pos
                        pos += dur
                    pitch = el.find("pitch")
                    if pitch is not None and el.find("rest") is None and el.find("cue") is None and dur > 0:
                        step = (pitch.findtext("step") or "C").strip().upper()
                        alter = round(float(pitch.findtext("alter") or 0))
                        octv = int(pitch.findtext("octave") or 4)
                        midi = 12 * (octv + 1) + STEP[step] + alter + transpose
                        ties = {t.get("type") for t in el.findall("tie")} | \
                               {t.get("type") for t in el.findall("notations/tied")}
                        md.notes.append(_Note(tk(s), tk(s + dur), midi, vel,
                                              (el.findtext("staff"), el.findtext("voice"), midi),
                                              "start" in ties, "stop" in ties))
                maxpos = max(maxpos, pos)

            md.length = tk(maxpos)
            md.endings = ending_state
            if close_ending:
                ending_state = None
            out.append(md)
        return out

    @staticmethod
    def _merge_ties(notes: List[_Note]) -> List[_Note]:
        notes = sorted(notes, key=lambda n: n.start)
        open_: Dict[tuple, _Note] = {}
        res: List[_Note] = []
        for n in notes:
            if n.tie_stop and n.key in open_ and abs(open_[n.key].end - n.start) <= 2:
                head = open_.pop(n.key)
                head.end = max(head.end, n.end)
                if n.tie_start:
                    open_[n.key] = head
                continue
            res.append(n)
            if n.tie_start:
                open_[n.key] = n
        return res

    @staticmethod
    def _expand_repeats(ms: List[_Measure]) -> List[int]:
        seq: List[int] = []
        i, start, plays, guard = 0, 0, {}, 0
        while i < len(ms) and guard < 10_000:
            guard += 1
            m = ms[i]
            if m.fwd:
                start = i
            cur = plays.get(start, 1)
            if m.endings and cur not in m.endings:
                i += 1
                continue
            seq.append(i)
            if m.bwd:
                if cur < m.times:
                    plays[start] = cur + 1
                    i = start
                    continue
                start = i + 1
            i += 1
        return seq


def parse_musicxml(path: str, cfg: MidiConfiguration = default_config) -> Score:
    return MusicXMLParser(cfg).parse(path)
