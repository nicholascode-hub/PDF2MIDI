"""Escrita (e leitura de verificação) de arquivos MIDI Standard, formato 1."""
from __future__ import annotations

import math
import struct
from typing import Dict, List, Tuple

from config import MidiConfiguration, Score, default_config

# ordem dentro do mesmo tick: note-off < meta < program < note-on
_ORD_OFF, _ORD_META, _ORD_PROG, _ORD_ON = 0, 1, 2, 3


def encode_vlq(value: int) -> bytes:
    """Variable-length quantity MIDI: big-endian, 7 bits por byte, bit 7 = continuação."""
    if not 0 <= value <= 0x0FFFFFFF:
        raise ValueError(f"Valor {value} fora do range VLQ")
    out = [value & 0x7F]
    value >>= 7
    while value:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(out))


def _meta(kind: int, data: bytes) -> bytes:
    return b"\xFF" + bytes([kind]) + encode_vlq(len(data)) + data


def _track_chunk(items: List[Tuple[int, int, bytes]], end_tick: int) -> bytes:
    items.sort(key=lambda x: (x[0], x[1]))
    out = bytearray()
    last = 0
    for tick, _, payload in items:
        out += encode_vlq(tick - last) + payload
        last = tick
    out += encode_vlq(max(0, end_tick - last)) + b"\xFF\x2F\x00"
    return b"MTrk" + struct.pack(">I", len(out)) + bytes(out)


def build_midi(score: Score, cfg: MidiConfiguration = default_config) -> bytes:
    # --- faixa 0: andamento / compasso (conductor track) ---
    cond: List[Tuple[int, int, bytes]] = [(0, _ORD_META, _meta(0x03, score.title.encode("utf-8")[:255]))]
    tempos = sorted(dict(score.tempos).items())
    if not tempos or tempos[0][0] != 0:
        tempos.insert(0, (0, cfg.default_bpm))
    for tick, bpm in tempos:
        mpqn = min(0xFFFFFF, max(1, round(60_000_000 / bpm)))
        cond.append((tick, _ORD_META, _meta(0x51, mpqn.to_bytes(3, "big"))))
    sigs = sorted({t: (n, d) for t, n, d in score.time_signatures}.items())
    if not sigs or sigs[0][0] != 0:
        sigs.insert(0, (0, (4, 4)))
    for tick, (num, den) in sigs:
        cond.append((tick, _ORD_META, _meta(0x58, bytes([num, int(math.log2(den)), 24, 8]))))
    end = score.end_tick
    chunks = [_track_chunk(cond, end)]

    # --- uma faixa por parte ---
    for tr in score.tracks:
        items: List[Tuple[int, int, bytes]] = [(0, _ORD_META, _meta(0x03, tr.name.encode("utf-8")[:255]))]
        if tr.channel != 9:
            items.append((0, _ORD_PROG, bytes([0xC0 | tr.channel, tr.program & 0x7F])))
        for e in tr.events:
            e.validate()
            if e.is_on:
                items.append((e.tick, _ORD_ON, bytes([0x90 | e.channel, e.note, e.velocity])))
            else:
                items.append((e.tick, _ORD_OFF, bytes([0x80 | e.channel, e.note, 64])))
        chunks.append(_track_chunk(items, end))

    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), score.ppq)
    return header + b"".join(chunks)


def write_midi(score: Score, path: str, cfg: MidiConfiguration = default_config) -> Dict:
    if score.note_count == 0:
        raise ValueError("A partitura não contém nenhuma nota para gravar.")
    data = build_midi(score, cfg)
    with open(path, "wb") as f:
        f.write(data)
    return read_summary(path)  # re-lê o arquivo para garantir que está íntegro


def read_summary(path: str) -> Dict:
    """Leitor mínimo usado como auto-verificação do arquivo gerado."""
    with open(path, "rb") as f:
        d = f.read()
    if d[:4] != b"MThd":
        raise ValueError("Cabeçalho MThd ausente")
    hlen, fmt, ntrk, ppq = struct.unpack(">IHHH", d[4:14])
    pos, ons, offs, tracks = 8 + hlen, 0, 0, 0
    while pos < len(d):
        if d[pos:pos + 4] != b"MTrk":
            raise ValueError(f"Chunk MTrk esperado em {pos}")
        ln = struct.unpack(">I", d[pos + 4:pos + 8])[0]
        p, end, status, ended = pos + 8, pos + 8 + ln, 0, False
        while p < end:
            while d[p] & 0x80:      # delta VLQ
                p += 1
            p += 1
            b = d[p]
            if b == 0xFF:
                kind = d[p + 1]
                p += 2
                l = 0
                while True:
                    c = d[p]; p += 1
                    l = (l << 7) | (c & 0x7F)
                    if not c & 0x80:
                        break
                p += l
                if kind == 0x2F:
                    ended = True
                continue
            if b & 0x80:
                status = b; p += 1
            kind = status & 0xF0
            n = 1 if kind in (0xC0, 0xD0) else 2
            if kind == 0x90 and d[p + 1] > 0:
                ons += 1
            elif kind in (0x80, 0x90):
                offs += 1
            p += n
        if not ended or p != end:
            raise ValueError("Track mal formado (sem End of Track)")
        tracks += 1
        pos = end
    if tracks != ntrk:
        raise ValueError("Número de tracks não confere com o cabeçalho")
    return {"format": fmt, "tracks": tracks, "ppq": ppq, "note_on": ons, "note_off": offs, "bytes": len(d)}
