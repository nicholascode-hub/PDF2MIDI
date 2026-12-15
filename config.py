"""Modelos de dados e configuração central do projeto."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class MidiConfiguration:
    ppq: int = 480                 # pulsos por semínima
    default_bpm: float = 120.0     # usado se a partitura não indicar andamento
    default_velocity: int = 80     # usado se não houver dinâmica (mf ≈ 88)
    dpi: int = 300                 # resolução da rasterização do PDF

    def __post_init__(self):
        if not 1 <= self.ppq <= 32767:
            raise ValueError("ppq deve estar entre 1 e 32767")
        if not 1 <= self.default_bpm <= 999:
            raise ValueError("default_bpm deve estar entre 1 e 999")
        if not 1 <= self.default_velocity <= 127:
            raise ValueError("default_velocity deve estar entre 1 e 127")


@dataclass
class NoteEvent:
    tick: int
    note: int
    velocity: int
    is_on: bool = True
    channel: int = 0

    def validate(self) -> None:
        if not 0 <= self.note <= 127:
            raise ValueError(f"Nota {self.note} fora de 0-127")
        if not 0 <= self.channel <= 15:
            raise ValueError(f"Canal {self.channel} fora de 0-15")
        if self.is_on and not 1 <= self.velocity <= 127:
            raise ValueError(f"Velocity {self.velocity} fora de 1-127")
        if self.tick < 0:
            raise ValueError("tick negativo")


@dataclass
class MusicTrack:
    name: str
    channel: int = 0
    program: int = 0                       # 0-127 (General MIDI)
    events: List[NoteEvent] = field(default_factory=list)

    @property
    def note_count(self) -> int:
        return sum(1 for e in self.events if e.is_on)


@dataclass
class Score:
    title: str = "Untitled"
    ppq: int = 480
    tracks: List[MusicTrack] = field(default_factory=list)
    tempos: List[Tuple[int, float]] = field(default_factory=list)            # (tick, bpm)
    time_signatures: List[Tuple[int, int, int]] = field(default_factory=list)  # (tick, num, den)
    length_ticks: int = 0

    @property
    def note_count(self) -> int:
        return sum(t.note_count for t in self.tracks)

    @property
    def end_tick(self) -> int:
        last = max((e.tick for t in self.tracks for e in t.events), default=0)
        return max(last, self.length_ticks)

    def append(self, other: "Score") -> None:
        """Concatena outra partitura depois desta (usado para PDFs de várias páginas)."""
        if other.ppq != self.ppq:
            raise ValueError("ppq diferente entre partituras")
        off = self.end_tick
        for i, ot in enumerate(other.tracks):
            if i >= len(self.tracks):
                self.tracks.append(MusicTrack(ot.name, ot.channel, ot.program))
            self.tracks[i].events.extend(
                NoteEvent(e.tick + off, e.note, e.velocity, e.is_on, self.tracks[i].channel)
                for e in ot.events)
        self.tempos += [(t + off, b) for t, b in other.tempos]
        self.time_signatures += [(t + off, n, d) for t, n, d in other.time_signatures]
        self.length_ticks = off + other.length_ticks


default_config = MidiConfiguration()
