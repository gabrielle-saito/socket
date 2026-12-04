"""Aba Mouse e teclado — RF6 (mover), RF7 (cliques e rolagem), RF8 (teclado)."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict

TECLAS_RAPIDAS = [
    ("Enter", ["enter"]), ("Esc", ["esc"]), ("Tab", ["tab"]), ("Backspace", ["backspace"]),
    ("Delete", ["delete"]), ("Espaço", ["space"]), ("↑", ["up"]), ("↓", ["down"]), ("←", ["left"]),
    ("→", ["right"]), ("Home", ["home"]), ("End", ["end"]), ("Win", ["win"]), ("Win+R", ["win", "r"]),
    ("Win+D", ["win", "d"]), ("Alt+Tab", ["alt", "tab"]), ("Ctrl+C", ["ctrl", "c"]), ("Ctrl+V", ["ctrl", "v"]),
    ("Ctrl+A", ["ctrl", "a"]), ("Ctrl+Z", ["ctrl", "z"]), ("Ctrl+S", ["ctrl", "s"]), ("Alt+F4", ["alt", "f4"]),
]


class AbaEntrada(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=10)
        self.painel = painel
        self.v_pos = tk.StringVar(value="Posição do cursor no agente: —")

        # ------------------------------------------------------------ RF6
        mover = ttk.LabelFrame(self, text=" Mover o mouse (RF6) ", padding=8)
        mover.pack(fill="x")
        self.v_x, self.v_y = tk.StringVar(value="400"), tk.StringVar(value="300")
        self.v_abs = tk.BooleanVar(value=True)
        ttk.Label(mover, text="X").grid(row=0, column=0)
        ttk.Spinbox(mover, from_=-10000, to=10000, width=7, textvariable=self.v_x).grid(row=0, column=1, padx=4)
        ttk.Label(mover, text="Y").grid(row=0, column=2)
        ttk.Spinbox(mover, from_=-10000, to=10000, width=7, textvariable=self.v_y).grid(row=0, column=3, padx=4)
        ttk.Radiobutton(mover, text="absoluto (posição na tela)", value=True, variable=self.v_abs).grid(row=0, column=4, padx=6)
        ttk.Radiobutton(mover, text="relativo (deslocamento)", value=False, variable=self.v_abs).grid(row=0, column=5)
        ttk.Button(mover, text="Mover", command=self.mover).grid(row=0, column=6, padx=8)
        setas = ttk.Frame(mover)
        setas.grid(row=1, column=0, columnspan=7, sticky="w", pady=(8, 0))
        ttk.Label(setas, text="Empurrar (relativo):").pack(side="left")
        self.v_passo = tk.StringVar(value="50")
        ttk.Spinbox(setas, from_=1, to=2000, width=5, textvariable=self.v_passo).pack(side="left", padx=4)
        for texto, dx, dy in (("←", -1, 0), ("↑", 0, -1), ("↓", 0, 1), ("→", 1, 0)):
            ttk.Button(setas, text=texto, width=3, command=lambda a=dx, b=dy: self.empurrar(a, b)).pack(side="left", padx=1)
        ttk.Label(setas, textvariable=self.v_pos, foreground="#1b5e20").pack(side="left", padx=16)

        # ------------------------------------------------------------ RF7
        clique = ttk.LabelFrame(self, text=" Cliques e rolagem (RF7) ", padding=8)
        clique.pack(fill="x", pady=8)
        self.v_na_posicao = tk.BooleanVar(value=False)
        for texto, botao, duplo in (("Clique esquerdo", "esq", False), ("Clique direito", "dir", False),
                                    ("Clique do meio", "meio", False), ("Duplo clique", "esq", True)):
            ttk.Button(clique, text=texto, command=lambda b=botao, d=duplo: self.clicar(b, d)).pack(side="left", padx=2)
        ttk.Checkbutton(clique, text="clicar em X/Y acima", variable=self.v_na_posicao).pack(side="left", padx=8)
        ttk.Separator(clique, orient="vertical").pack(side="left", fill="y", padx=8)
        self.v_rolagem = tk.StringVar(value="3")
        ttk.Label(clique, text="Rolar").pack(side="left")
        ttk.Spinbox(clique, from_=1, to=50, width=4, textvariable=self.v_rolagem).pack(side="left", padx=4)
        for texto, dx, dy in (("▲", 0, 1), ("▼", 0, -1), ("◀", -1, 0), ("▶", 1, 0)):
            ttk.Button(clique, text=texto, width=3, command=lambda a=dx, b=dy: self.rolar(a, b)).pack(side="left", padx=1)

        # ------------------------------------------------------------ RF8
        teclado = ttk.LabelFrame(self, text=" Teclado (RF8) ", padding=8)
        teclado.pack(fill="x")
        ttk.Label(teclado, text="Texto:").grid(row=0, column=0, sticky="w")
        self.e_texto = ttk.Entry(teclado, width=60)
        self.e_texto.grid(row=0, column=1, sticky="ew", padx=6)
        self.e_texto.bind("<Return>", lambda _e: self.digitar())
        ttk.Button(teclado, text="Digitar no agente", command=self.digitar).grid(row=0, column=2)
        ttk.Label(teclado, text="Combinação:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.e_combo = ttk.Entry(teclado, width=30)
        self.e_combo.insert(0, "ctrl+shift+esc")
        self.e_combo.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        self.e_combo.bind("<Return>", lambda _e: self.combo_digitado())
        ttk.Button(teclado, text="Enviar combinação", command=self.combo_digitado).grid(row=1, column=2, pady=(6, 0))
        ttk.Label(teclado, foreground="#666", text="Nomes aceitos: ctrl, shift, alt, win, enter, esc, tab, space, "
                  "backspace, delete, up/down/left/right, home, end, pageup, pagedown, f1…f20, letras e dígitos."
                  ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 6))
        rapidas = ttk.Frame(teclado)
        rapidas.grid(row=3, column=0, columnspan=3, sticky="w")
        for i, (texto, combo) in enumerate(TECLAS_RAPIDAS):
            ttk.Button(rapidas, text=texto, width=9, command=lambda c=combo: self.enviar_combo(c)).grid(
                row=i // 11, column=i % 11, padx=1, pady=1)
        teclado.columnconfigure(1, weight=1)

        ttk.Label(self, foreground="#555", wraplength=900, justify="left",
                  text="Dica: na aba \"Tela (mini-VNC)\" dá para controlar clicando e digitando direto na imagem. "
                       "Observação: Ctrl+Alt+Del não pode ser injetado por nenhum programa (sequência de atenção "
                       "segura do Windows).").pack(anchor="w", pady=(10, 0))

    # ---------------------------------------------------------------- ações
    def _inteiro(self, var: tk.StringVar, padrao: int = 0) -> int:
        try:
            return int(float(var.get()))
        except ValueError:
            return padrao

    def _atualizar_posicao(self, dados: Dict[str, Any]) -> None:
        if "x" in dados:
            self.v_pos.set(f"Posição do cursor no agente: ({dados['x']}, {dados['y']})")

    def mover(self) -> None:
        self.painel.pedir("MOUSE_MOVE", {"x": self._inteiro(self.v_x), "y": self._inteiro(self.v_y),
                                         "abs": bool(self.v_abs.get())}, ok=self._atualizar_posicao)

    def empurrar(self, dx: int, dy: int) -> None:
        passo = self._inteiro(self.v_passo, 50)
        self.painel.pedir("MOUSE_MOVE", {"x": dx * passo, "y": dy * passo, "abs": False}, ok=self._atualizar_posicao)

    def clicar(self, botao: str, duplo: bool) -> None:
        args: Dict[str, Any] = {"botao": botao, "duplo": duplo}
        if self.v_na_posicao.get():
            args.update(x=self._inteiro(self.v_x), y=self._inteiro(self.v_y))
        self.painel.pedir("MOUSE_CLICK", args, ok=self._atualizar_posicao)

    def rolar(self, dx: int, dy: int) -> None:
        n = self._inteiro(self.v_rolagem, 3)
        self.painel.pedir("MOUSE_SCROLL", {"dx": dx * n, "dy": dy * n})

    def digitar(self) -> None:
        texto = self.e_texto.get()
        if texto:
            self.painel.pedir("KEY", {"texto": texto}, ok=lambda _d: self.painel.app.status(
                f"{len(texto)} caractere(s) digitado(s) no agente."))

    def combo_digitado(self) -> None:
        partes = [p.strip() for p in self.e_combo.get().split("+") if p.strip()]
        if partes:
            self.enviar_combo(partes)

    def enviar_combo(self, combo) -> None:
        self.painel.pedir("KEY", {"combo": list(combo)}, ok=lambda _d: self.painel.app.status(
            f"Combinação {'+'.join(combo)} enviada."))
