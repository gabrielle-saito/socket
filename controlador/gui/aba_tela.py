"""Aba Tela — RF9 (captura sob demanda) e RF10 (tela contínua "mini-VNC" com controle).

Com "Controlar" marcado, cliques, arrastes, rolagem e teclas feitos sobre a
imagem são convertidos em MOUSE_*/KEY com as coordenadas reais da tela do agente.
"""
from __future__ import annotations

import base64
import io
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

from PIL import Image, ImageTk

from comum.util import formatar_bytes

ESCALAS = {"100%": 1.0, "75%": 0.75, "50%": 0.5, "35%": 0.35}
BOTOES_TK = {1: "esq", 2: "meio", 3: "dir"} if sys.platform != "darwin" else {1: "esq", 2: "dir", 3: "meio"}
MASCARA_ALT = 0x20000 if sys.platform == "win32" else 0x0008

TECLAS_TK = {
    "Return": "enter", "KP_Enter": "enter", "BackSpace": "backspace", "Tab": "tab", "ISO_Left_Tab": "tab",
    "Escape": "esc", "Delete": "delete", "Insert": "insert", "Home": "home", "End": "end",
    "Prior": "page_up", "Next": "page_down", "Up": "up", "Down": "down", "Left": "left", "Right": "right",
    "space": "space", "Win_L": "cmd", "Win_R": "cmd", "Super_L": "cmd", "Super_R": "cmd",
    "App": "menu", "Menu": "menu", "Caps_Lock": "caps_lock",
}
TECLAS_TK.update({f"F{i}": f"f{i}" for i in range(1, 13)})
MODIFICADORES_TK = {"Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
                    "ISO_Level3_Shift", "Num_Lock", "Scroll_Lock"}


class AbaTela(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=6)
        self.painel = painel
        self.app = painel.app
        self._lock = threading.Lock()
        self._fb: Optional[Image.Image] = None       # "framebuffer" local (tamanho da imagem recebida)
        self._monitor: Optional[Dict[str, int]] = None
        self._id_fluxo: Optional[str] = None
        self._render_pendente = False
        self._foto = None
        self._vis = None                               # (ox, oy, escala_exibicao, largura_fb, altura_fb)
        self._quadros = 0
        self._bytes = 0
        self._t_estatistica = time.monotonic()
        self._pos_pendente = None
        self._conexoes_assinadas = set()

        barra = ttk.Frame(self)
        barra.pack(fill="x")
        ttk.Button(barra, text="Capturar tela (RF9)", command=self.capturar).pack(side="left")
        self.b_iniciar = ttk.Button(barra, text="▶ Transmitir contínuo (RF10)", command=self.iniciar)
        self.b_iniciar.pack(side="left", padx=4)
        self.b_parar = ttk.Button(barra, text="■ Parar", command=self.parar, state="disabled")
        self.b_parar.pack(side="left")
        ttk.Separator(barra, orient="vertical").pack(side="left", fill="y", padx=8)
        self.v_monitor = tk.StringVar(value="1")
        self.v_escala = tk.StringVar(value="75%")
        self.v_qualidade = tk.StringVar(value="55")
        self.v_fps = tk.StringVar(value="8")
        for rotulo, widget in (
                ("Monitor", ttk.Spinbox(barra, from_=0, to=8, width=3, textvariable=self.v_monitor)),
                ("Escala", ttk.Combobox(barra, values=list(ESCALAS), width=5, textvariable=self.v_escala, state="readonly")),
                ("Qualidade JPEG", ttk.Spinbox(barra, from_=10, to=95, width=4, textvariable=self.v_qualidade)),
                ("FPS", ttk.Spinbox(barra, from_=1, to=30, width=3, textvariable=self.v_fps))):
            ttk.Label(barra, text=rotulo).pack(side="left", padx=(6, 2))
            widget.pack(side="left")
        self.v_controlar = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra, text="Controlar com mouse/teclado sobre a imagem",
                        variable=self.v_controlar).pack(side="left", padx=10)
        ttk.Button(barra, text="Salvar imagem…", command=self.salvar).pack(side="right")

        self.v_estatistica = tk.StringVar(value="Sem imagem. Use \"Capturar tela\" ou \"Transmitir contínuo\".")
        ttk.Label(self, textvariable=self.v_estatistica, foreground="#555").pack(fill="x", pady=4)

        self.canvas = tk.Canvas(self, bg="#202124", highlightthickness=2, highlightbackground="#444",
                                highlightcolor="#1e88e5", takefocus=1, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self._item = self.canvas.create_image(0, 0, anchor="nw")
        self._texto = self.canvas.create_text(20, 20, anchor="nw", fill="#bbbbbb", font=("Segoe UI", 11),
                                              text="A imagem da tela do agente aparece aqui.")
        self.canvas.bind("<Configure>", lambda _e: self._agendar_render())
        for numero in (1, 2, 3):
            self.canvas.bind(f"<ButtonPress-{numero}>", lambda e, n=numero: self._botao(e, n, "pressionar"))
            self.canvas.bind(f"<ButtonRelease-{numero}>", lambda e, n=numero: self._botao(e, n, "soltar"))
        self.canvas.bind("<Motion>", self._movimento)
        self.canvas.bind("<MouseWheel>", self._roda)
        self.canvas.bind("<Button-4>", lambda e: self._rolar(e, 1))
        self.canvas.bind("<Button-5>", lambda e: self._rolar(e, -1))
        self.canvas.bind("<KeyPress>", self._tecla)
        self.after(40, self._laco_mouse)
        self.after(1000, self._laco_estatistica)

    # ============================================================ conexão
    def ao_nova_conexao(self, conexao) -> None:
        if id(conexao) not in self._conexoes_assinadas:
            conexao.assinar("FRAME", self._ao_quadro)
            conexao.assinar("TELA_ERRO", self._ao_erro_fluxo)
            self._conexoes_assinadas.add(id(conexao))

    def ao_desconectar(self) -> None:
        self._id_fluxo = None
        self.b_iniciar.configure(state="normal")
        self.b_parar.configure(state="disabled")

    def _parametros(self) -> Dict[str, Any]:
        def inteiro(var, padrao):
            try:
                return int(var.get())
            except ValueError:
                return padrao
        return {"monitor": inteiro(self.v_monitor, 1), "escala": ESCALAS.get(self.v_escala.get(), 0.75),
                "qualidade": inteiro(self.v_qualidade, 55), "fps": inteiro(self.v_fps, 8)}

    # ============================================================ RF9
    def capturar(self) -> None:
        p = self._parametros()
        self.v_estatistica.set("capturando…")
        self.painel.pedir("SCREENSHOT", {"formato": "png", "escala": p["escala"], "monitor": p["monitor"]},
                          ok=self._ao_captura, erro=self._erro)

    def _ao_captura(self, d: Dict[str, Any]) -> None:
        img = Image.open(io.BytesIO(base64.b64decode(d["imagem"]))).convert("RGB")
        with self._lock:
            self._fb = img
            self._monitor = d.get("monitor")
        m = d.get("monitor") or {}
        self.v_estatistica.set(f"Captura PNG {d['largura']}x{d['altura']} ({formatar_bytes(d['bytes'])}) — "
                               f"monitor {m.get('indice')} de {d.get('monitores')} ({m.get('largura')}x{m.get('altura')})")
        self._agendar_render()

    # ============================================================ RF10
    def iniciar(self) -> None:
        p = self._parametros()
        self._quadros, self._bytes, self._t_estatistica = 0, 0, time.monotonic()

        def ok(dados: Dict[str, Any]) -> None:
            self._id_fluxo = dados.get("fluxo")
            self.b_iniciar.configure(state="disabled")
            self.b_parar.configure(state="normal")
            self.canvas.focus_set()

        def falhou(codigo: str, mensagem: str) -> None:
            self._id_fluxo = None
            self._erro(codigo, mensagem)

        # Os quadros carregam o id deste comando; já aceitamos quadros antes da resposta chegar.
        self._id_fluxo = self.painel.pedir("TELA_INICIAR", p, ok=ok, erro=falhou)

    def parar(self) -> None:
        self._id_fluxo = None
        self.b_iniciar.configure(state="normal")
        self.b_parar.configure(state="disabled")
        self.painel.pedir("TELA_PARAR", ok=lambda _d: self.v_estatistica.set("Transmissão parada."))

    def _ao_erro_fluxo(self, msg: Dict[str, Any]) -> None:   # thread leitora
        if msg.get("id") == self._id_fluxo:
            self.app.na_gui(self._erro, "TELA_INDISPONIVEL", msg.get("args", {}).get("mensagem", "?"))
            self.app.na_gui(self.ao_desconectar)

    def _ao_quadro(self, msg: Dict[str, Any]) -> None:       # thread leitora
        if self._id_fluxo is None or msg.get("id") != self._id_fluxo:
            return
        a = msg.get("args") or {}
        try:
            dados = base64.b64decode(a["imagem"])
            img = Image.open(io.BytesIO(dados))
            img.load()
            img = img.convert("RGB")
            tamanho = (int(a["total_largura"]), int(a["total_altura"]))
            with self._lock:
                if a.get("completo") or self._fb is None or self._fb.size != tamanho:
                    self._fb = Image.new("RGB", tamanho)
                self._fb.paste(img, (int(a["x"]), int(a["y"])))
                self._monitor = a.get("monitor")
        except Exception:
            return
        self._quadros += 1
        self._bytes += len(dados)
        self._agendar_render()

    def _erro(self, codigo: str, mensagem: str) -> None:
        self.v_estatistica.set(f"Erro {codigo}: {mensagem}")

    # ============================================================ desenho
    def _agendar_render(self) -> None:
        if not self._render_pendente:
            self._render_pendente = True
            self.app.na_gui(self._render)

    def _render(self) -> None:
        self._render_pendente = False
        largura_c, altura_c = max(self.canvas.winfo_width(), 2), max(self.canvas.winfo_height(), 2)
        with self._lock:
            if self._fb is None:
                return
            largura_f, altura_f = self._fb.size
            k = min(largura_c / largura_f, altura_c / altura_f)
            tamanho = (max(1, int(largura_f * k)), max(1, int(altura_f * k)))
            img = self._fb.resize(tamanho, Image.BILINEAR) if tamanho != self._fb.size else self._fb.copy()
        ox, oy = (largura_c - tamanho[0]) // 2, (altura_c - tamanho[1]) // 2
        self._foto = ImageTk.PhotoImage(img)
        self.canvas.itemconfigure(self._item, image=self._foto)
        self.canvas.coords(self._item, ox, oy)
        self.canvas.itemconfigure(self._texto, text="")
        self._vis = (ox, oy, k, largura_f, altura_f)

    def _laco_estatistica(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if self._id_fluxo:
            agora = time.monotonic()
            dt = max(agora - self._t_estatistica, 0.001)
            self.v_estatistica.set(f"Transmitindo: {self._quadros / dt:.1f} atualizações/s, "
                                   f"{formatar_bytes(self._bytes / dt)}/s  (só envia as regiões da tela que mudaram)"
                                   + ("  •  CONTROLE ATIVO: clique na imagem para focar" if self.v_controlar.get() else ""))
            self._quadros, self._bytes, self._t_estatistica = 0, 0, agora
        self.after(1000, self._laco_estatistica)

    def salvar(self) -> None:
        with self._lock:
            img = self._fb.copy() if self._fb is not None else None
        if img is None:
            messagebox.showinfo("Salvar", "Ainda não há imagem.", parent=self)
            return
        caminho = filedialog.asksaveasfilename(parent=self, defaultextension=".png",
                                               filetypes=[("PNG", "*.png")], initialfile="tela_agente.png")
        if caminho:
            img.save(caminho)

    # ============================================================ controle
    def _controlando(self) -> bool:
        return bool(self.v_controlar.get()) and self.painel.conexao.conectada and self._vis is not None

    def _para_tela(self, cx: int, cy: int):
        """Coordenada no canvas -> coordenada real na tela do agente."""
        vis, monitor = self._vis, self._monitor
        if not vis or not monitor:
            return None
        ox, oy, k, largura_f, altura_f = vis
        fx, fy = (cx - ox) / k, (cy - oy) / k
        if not (0 <= fx < largura_f and 0 <= fy < altura_f):
            return None
        return (int(monitor["left"] + fx * monitor["largura"] / largura_f),
                int(monitor["top"] + fy * monitor["altura"] / altura_f))

    def _enviar(self, acao: str, args: Dict[str, Any]) -> None:
        self.painel.pedir(acao, args, erro=self._erro)

    def _botao(self, evento, numero: int, modo: str) -> None:
        self.canvas.focus_set()
        if not self._controlando():
            return
        ponto = self._para_tela(evento.x, evento.y)
        if ponto:
            self._pos_pendente = None
            self._enviar("MOUSE_CLICK", {"botao": BOTOES_TK.get(numero, "esq"), "modo": modo,
                                         "x": ponto[0], "y": ponto[1]})

    def _movimento(self, evento) -> None:
        if self._controlando():
            self._pos_pendente = (evento.x, evento.y)

    def _laco_mouse(self) -> None:
        """Envia no máximo ~25 movimentos/s (evita inundar a rede)."""
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if self._pos_pendente and self._controlando():
            ponto = self._para_tela(*self._pos_pendente)
            if ponto:
                self._enviar("MOUSE_MOVE", {"x": ponto[0], "y": ponto[1], "abs": True})
        self._pos_pendente = None
        self.after(40, self._laco_mouse)

    def _roda(self, evento) -> None:
        passos = int(evento.delta / 120) or (1 if evento.delta > 0 else -1)
        self._rolar(evento, passos)

    def _rolar(self, evento, passos: int) -> None:
        if self._controlando():
            self._enviar("MOUSE_SCROLL", {"dx": 0, "dy": passos})

    def _tecla(self, evento):
        if not self._controlando():
            return None
        if evento.keysym in MODIFICADORES_TK:
            return "break"
        ctrl = bool(evento.state & 0x0004)
        shift = bool(evento.state & 0x0001)
        alt = bool(evento.state & MASCARA_ALT)
        char = evento.char
        imprimivel = len(char) == 1 and char.isprintable()
        altgr = sys.platform == "win32" and ctrl and alt and imprimivel  # AltGr = Ctrl+Alt no Windows
        if imprimivel and (not (ctrl or alt) or altgr):
            self._enviar("KEY", {"texto": char})
            return "break"
        nome = TECLAS_TK.get(evento.keysym)
        if nome is None:
            if len(evento.keysym) == 1:
                nome = evento.keysym.lower()
            else:
                return "break"
        combo = [m for m, ativo in (("ctrl", ctrl), ("alt", alt), ("shift", shift)) if ativo] + [nome]
        self._enviar("KEY", {"combo": combo})
        return "break"
