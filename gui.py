"""Interface gráfica (Tkinter): pré-visualiza o PDF, mostra o processamento e gera o MIDI."""
from __future__ import annotations

import base64
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from config import MidiConfiguration, Score
from omr_engines import AudiverisEngine, available_engines, install_engine
from pipeline import convert

COLORS = ["#2b7de9", "#e8590c", "#2f9e44", "#ae3ec9", "#e03131", "#0c8599", "#f08c00", "#5c7cfa"]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PDF → MIDI  |  Partitura para DAW")
        self.geometry("1150x780")
        self.minsize(900, 600)
        self.q: "queue.Queue" = queue.Queue()
        self.doc = None
        self.page = 0
        self._img = None
        self.running = False
        self.score: Score | None = None
        self._build()
        self.after(100, self._poll)

    # ---------------- UI ----------------
    def _build(self):
        top = ttk.Frame(self, padding=8); top.pack(fill="x")
        self.in_var, self.out_var = tk.StringVar(), tk.StringVar()
        self.engine_var = tk.StringVar(value="auto")
        self.aud_var = tk.StringVar(value=AudiverisEngine.find() or "")
        self.dpi_var = tk.IntVar(value=300)

        ttk.Label(top, text="Partitura:").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.in_var).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(top, text="Abrir…", command=self.pick_input).grid(row=0, column=2)
        ttk.Label(top, text="Salvar MIDI:").grid(row=1, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.out_var).grid(row=1, column=1, sticky="ew", padx=4)
        ttk.Button(top, text="Destino…", command=self.pick_output).grid(row=1, column=2)

        opt = ttk.Frame(top); opt.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        ttk.Label(opt, text="Motor OMR:").pack(side="left")
        ttk.Combobox(opt, textvariable=self.engine_var, width=10, state="readonly",
                     values=["auto", "audiveris", "homr", "oemer"]).pack(side="left", padx=4)
        ttk.Label(opt, text="DPI:").pack(side="left", padx=(10, 0))
        ttk.Spinbox(opt, from_=150, to=600, increment=50, width=5, textvariable=self.dpi_var).pack(side="left", padx=4)
        ttk.Label(opt, text="Audiveris:").pack(side="left", padx=(10, 0))
        ttk.Entry(opt, textvariable=self.aud_var, width=40).pack(side="left", padx=4, fill="x", expand=True)
        ttk.Button(opt, text="…", width=3, command=self.pick_aud).pack(side="left")
        top.columnconfigure(1, weight=1)

        mid = ttk.PanedWindow(self, orient="horizontal"); mid.pack(fill="both", expand=True, padx=8)
        left = ttk.LabelFrame(mid, text="Pré-visualização"); mid.add(left, weight=1)
        nav = ttk.Frame(left); nav.pack(fill="x")
        ttk.Button(nav, text="◀", width=3, command=lambda: self.show_page(self.page - 1)).pack(side="left")
        self.page_lbl = ttk.Label(nav, text="—"); self.page_lbl.pack(side="left", padx=8)
        ttk.Button(nav, text="▶", width=3, command=lambda: self.show_page(self.page + 1)).pack(side="left")
        self.canvas = tk.Canvas(left, bg="#888", width=460)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.canvas.pack(fill="both", expand=True)

        right = ttk.LabelFrame(mid, text="Processamento"); mid.add(right, weight=1)
        self.log = scrolledtext.ScrolledText(right, height=18, state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)

        bot = ttk.Frame(self, padding=8); bot.pack(fill="x")
        self.bar = ttk.Progressbar(bot, maximum=100); self.bar.pack(fill="x")
        self.status = ttk.Label(bot, text="Pronto."); self.status.pack(anchor="w", pady=2)
        self.roll = tk.Canvas(bot, height=110, bg="#16181d", highlightthickness=0)
        self.roll.pack(fill="x", pady=4)
        btns = ttk.Frame(bot); btns.pack(fill="x")
        self.go = ttk.Button(btns, text="▶ Converter para MIDI", command=self.start)
        self.go.pack(side="left")
        ttk.Button(btns, text="Abrir pasta do MIDI", command=self.open_folder).pack(side="left", padx=6)
        self.inst = ttk.Button(btns, text="Instalar homr (OMR)", command=self.install_homr)
        self.inst.pack(side="left", padx=6)
        self.refresh_engines()

    def refresh_engines(self):
        engines = available_engines(self.aud_var.get() or None)
        self.say("Motores OMR detectados: " + (", ".join(engines) if engines else
                 "nenhum — clique em 'Instalar homr (OMR)' ou instale o Audiveris (veja o README)"))

    def install_homr(self):
        if self.running:
            return
        if not messagebox.askyesno("Instalar homr", "Isso executa 'pip install homr' (pode baixar centenas de MB "
                                   "e demorar). Continuar?"):
            return
        self.running = True
        self.inst.state(["disabled"]); self.go.state(["disabled"])
        self.bar.configure(mode="indeterminate"); self.bar.start(15)
        self.status.config(text="Instalando homr…")

        def work():
            try:
                install_engine("homr", lambda m: self.q.put(("log", m)))
                self.q.put(("installed", None))
            except Exception as e:
                self.q.put(("error", str(e), traceback.format_exc()))
        threading.Thread(target=work, daemon=True).start()

    # ---------------- ações ----------------
    def say(self, msg: str):
        self.log.configure(state="normal"); self.log.insert("end", msg + "\n")
        self.log.see("end"); self.log.configure(state="disabled")

    def pick_input(self):
        p = filedialog.askopenfilename(filetypes=[("Partituras", "*.pdf *.musicxml *.xml *.mxl"), ("Todos", "*.*")])
        if p:
            self.in_var.set(p)
            self.out_var.set(str(Path(p).with_suffix(".mid")))
            self.load_preview(p)

    def pick_output(self):
        p = filedialog.asksaveasfilename(defaultextension=".mid", filetypes=[("MIDI", "*.mid")])
        if p:
            self.out_var.set(p)

    def pick_aud(self):
        p = filedialog.askopenfilename()
        if p:
            self.aud_var.set(p)

    def load_preview(self, path: str):
        self.doc = None
        self.canvas.delete("all")
        if not path.lower().endswith(".pdf"):
            self.page_lbl.config(text="(prévia só para PDF)")
            return
        try:
            import pymupdf as fitz
            self.doc = fitz.open(path)
            self.show_page(0)
        except Exception as e:
            self.say(f"Não foi possível pré-visualizar: {e}")

    def show_page(self, n: int):
        if not self.doc or not 0 <= n < len(self.doc):
            return
        self.page = n
        import pymupdf as fitz
        pg = self.doc[n]
        z = 440 / pg.rect.width
        png = pg.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False).tobytes("png")
        self._img = tk.PhotoImage(data=base64.b64encode(png))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self._img)
        self.canvas.configure(scrollregion=(0, 0, self._img.width(), self._img.height()))
        self.page_lbl.config(text=f"Página {n + 1}/{len(self.doc)}")

    def start(self):
        if self.running:
            return
        src, dst = self.in_var.get().strip(), self.out_var.get().strip()
        if not src or not dst:
            messagebox.showwarning("Faltam dados", "Escolha a partitura e o destino do MIDI.")
            return
        self.running = True
        self.go.state(["disabled"])
        self.roll.delete("all")
        self.say(f"\n=== Convertendo {Path(src).name} ===")
        cfg = MidiConfiguration(dpi=int(self.dpi_var.get()))
        args = (src, dst, self.engine_var.get(), self.aud_var.get() or None, cfg)
        threading.Thread(target=self._worker, args=args, daemon=True).start()

    def _worker(self, src, dst, engine, aud, cfg):
        try:
            score = convert(src, dst, engine, aud, cfg,
                            progress=lambda f, m: self.q.put(("progress", f, m)),
                            log=lambda m: self.q.put(("log", m)),
                            on_page=lambda i: self.q.put(("page", i)))
            self.q.put(("done", score))
        except Exception as e:
            self.q.put(("error", str(e), traceback.format_exc()))

    def _poll(self):
        try:
            while True:
                kind, *a = self.q.get_nowait()
                if kind == "log":
                    self.say(a[0])
                elif kind == "progress":
                    self.bar["value"] = a[0] * 100
                    self.status.config(text=a[1])
                    self.say("• " + a[1])
                elif kind == "page":
                    self.show_page(a[0])
                elif kind == "installed":
                    self.running = False
                    self.bar.stop(); self.bar.configure(mode="determinate", value=0)
                    self.inst.state(["!disabled"]); self.go.state(["!disabled"])
                    self.status.config(text="homr instalado.")
                    self.refresh_engines()
                elif kind == "done":
                    self.finish(a[0])
                elif kind == "error":
                    self.running = False
                    self.bar.stop(); self.bar.configure(mode="determinate")
                    self.go.state(["!disabled"]); self.inst.state(["!disabled"])
                    self.status.config(text="Erro.")
                    self.say("✖ ERRO: " + a[0]); self.say(a[1])
                    messagebox.showerror("Falha na conversão", a[0])
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def finish(self, score: Score):
        self.running = False
        self.go.state(["!disabled"])
        self.score = score
        self.say(f"✔ MIDI salvo em: {self.out_var.get()}")
        self.draw_roll(score)

    def draw_roll(self, s: Score):
        self.roll.update_idletasks()
        w, h = max(self.roll.winfo_width(), 400), 110
        ev = [(t, e) for t in s.tracks for e in t.events if e.is_on]
        if not ev:
            return
        lo, hi = min(e.note for _, e in ev), max(e.note for _, e in ev)
        end = max(s.end_tick, 1)
        ends = {}
        for ti, t in enumerate(s.tracks):
            on = {}
            for e in sorted(t.events, key=lambda e: e.tick):
                if e.is_on:
                    on[e.note] = e.tick
                elif e.note in on:
                    x0, x1 = on.pop(e.note) / end * w, e.tick / end * w
                    y = h - 6 - (e.note - lo) / max(hi - lo, 1) * (h - 12)
                    self.roll.create_rectangle(x0, y - 2, max(x1, x0 + 1), y + 2, fill=COLORS[ti % 8], width=0)

    def open_folder(self):
        folder = str(Path(self.out_var.get() or ".").resolve().parent)
        if sys.platform.startswith("win"):
            os.startfile(folder)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
