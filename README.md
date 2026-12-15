# PDF → MIDI (partitura para DAW)

Lê PDFs de partitura, mostra o processamento e gera um `.mid` (formato 1) que abre em qualquer DAW
(Reaper, Ableton, FL Studio, Logic, Cubase, MuseScore…).

## Instalação
```bash
pip install -r requirements.txt
```
Instale **um** motor de OMR (reconhecimento óptico de partitura). Sem ele, só entram arquivos MusicXML:
| Motor | Como | Observação |
|---|---|---|
| **Audiveris** (recomendado p/ PDF) | https://github.com/Audiveris/audiveris/releases | exige Java; informe o caminho no campo "Audiveris" ou em `AUDIVERIS_PATH` |
| homr | `pip install homr` | deep learning; baixa modelos na 1ª execução |
| oemer | `pip install oemer` | alternativa |

> Dica: na interface, o botão **Instalar homr (OMR)** executa o `pip install homr` por você.
> O PDF precisa ser uma **partitura** (pauta + notas). Tabelas de cifras/apostilas de texto não geram MIDI.

## Uso
```bash
python main.py                              # interface gráfica
python main.py obra.pdf -o obra.mid         # linha de comando
python main.py obra.musicxml                # MusicXML/.mxl pula o OMR (resultado exato)
python -m pytest tests                      # testes
```

## Arquitetura
`gui.py / main.py` → `pipeline.py` → `omr_engines.py` (PDF→MusicXML) → `notation_parser.py` (MusicXML→Score) → `midi_writer.py` (Score→.mid) · modelos em `config.py`.

## Limites honestos
* A qualidade depende do OMR: PDFs vetoriais/limpos (MuseScore, Finale, Sibelius) saem bem; scans ruins, não.
  Sempre ouça/confira o resultado — o ideal é revisar o MusicXML no MuseScore.
* Repetições e casas 1/2 são expandidas; D.C./D.S./Coda, ornamentos e percussão não.
