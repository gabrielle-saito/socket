"""Aba Terminal — RF2 (execução remota de comandos)."""
from __future__ import annotations

import tkinter as tk
from tkinter import scrolledtext, ttk
from typing import Any, Dict, List

DICA = ("Comandos rodam no shell da máquina do agente (Windows: cmd.exe — ex.: dir, ipconfig, tasklist, whoami | "
        "Linux: /bin/sh — ex.: ls -la, uname -a, df -h).\n'cd pasta' muda a pasta da sessão. ↑/↓ = histórico. "
        "Programas interativos não são suportados; para abrir um programa (ex.: notepad), marque "
        "\"não aguardar\".\n\n")


class AbaTerminal(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=6)
        self.painel = painel
        self.cwd = "~"
        self._historico: List[str] = []
        self._pos_hist = 0

        self.saida = scrolledtext.ScrolledText(self, bg="#0c0c0c", fg="#e6e6e6", insertbackground="white",
                                               font=("Consolas", 10), wrap="char", state="disabled")
        self.saida.pack(fill="both", expand=True)
        self.saida.tag_configure("cmd", foreground="#7fd1ff", font=("Consolas", 10, "bold"))
        self.saida.tag_configure("erro", foreground="#ff6b6b")
        self.saida.tag_configure("info", foreground="#9aa0a6")
        self._escrever(DICA, "info")

        linha = ttk.Frame(self)
        linha.pack(fill="x", pady=(6, 0))
        self.v_prompt = tk.StringVar(value="~>")
        ttk.Label(linha, textvariable=self.v_prompt, font=("Consolas", 10, "bold")).pack(side="left")
        self.entrada = ttk.Entry(linha, font=("Consolas", 10))
        self.entrada.pack(side="left", fill="x", expand=True, padx=6)
        self.entrada.bind("<Return>", lambda _e: self.executar())
        self.entrada.bind("<Up>", lambda _e: self._navegar(-1))
        self.entrada.bind("<Down>", lambda _e: self._navegar(1))
        ttk.Label(linha, text="timeout (s)").pack(side="left")
        self.v_timeout = tk.StringVar(value="60")
        ttk.Spinbox(linha, from_=1, to=3600, width=5, textvariable=self.v_timeout).pack(side="left", padx=(4, 8))
        self.v_nao_aguardar = tk.BooleanVar(value=False)
        ttk.Checkbutton(linha, text="não aguardar (abrir programa)", variable=self.v_nao_aguardar).pack(side="left")
        ttk.Button(linha, text="Executar", command=self.executar).pack(side="left", padx=(8, 0))
        ttk.Button(linha, text="Limpar", command=self._limpar).pack(side="left", padx=(4, 0))

    def _escrever(self, texto: str, tag: str = "") -> None:
        self.saida.configure(state="normal")
        self.saida.insert("end", texto, (tag,) if tag else ())
        self.saida.see("end")
        self.saida.configure(state="disabled")

    def _limpar(self) -> None:
        self.saida.configure(state="normal")
        self.saida.delete("1.0", "end")
        self.saida.configure(state="disabled")

    def _navegar(self, passo: int) -> str:
        if not self._historico:
            return "break"
        self._pos_hist = max(0, min(len(self._historico), self._pos_hist + passo))
        texto = self._historico[self._pos_hist] if self._pos_hist < len(self._historico) else ""
        self.entrada.delete(0, "end")
        self.entrada.insert(0, texto)
        return "break"

    def executar(self, cmd: str = "") -> None:
        cmd = (cmd or self.entrada.get()).strip()
        if not cmd:
            return
        if not self._historico or self._historico[-1] != cmd:
            self._historico.append(cmd)
        self._pos_hist = len(self._historico)
        self.entrada.delete(0, "end")
        self._escrever(f"{self.cwd}> {cmd}\n", "cmd")
        try:
            timeout = int(self.v_timeout.get())
        except ValueError:
            timeout = 60
        args: Dict[str, Any] = {"cmd": cmd, "timeout": timeout}
        if self.v_nao_aguardar.get():
            args["aguardar"] = False
        self.painel.pedir("EXEC", args, ok=self._ao_resultado, erro=self._ao_erro)

    def _ao_resultado(self, dados: Dict[str, Any]) -> None:
        saida, erro = dados.get("stdout", ""), dados.get("stderr", "")
        if saida:
            self._escrever(saida if saida.endswith("\n") else saida + "\n")
        if erro:
            self._escrever(erro if erro.endswith("\n") else erro + "\n", "erro")
        if dados.get("truncado"):
            self._escrever("[saída truncada em 1 MiB]\n", "info")
        if dados.get("expirou"):
            estado = "TEMPO ESGOTADO — o processo e seus filhos foram encerrados"
        elif dados.get("codigo") is None:
            estado = "processo iniciado em segundo plano"
        else:
            estado = f"código de saída: {dados.get('codigo')}"
        self._escrever(f"[{estado} | {dados.get('duracao', 0):.2f} s]\n\n", "info")
        if dados.get("cwd"):
            self.cwd = dados["cwd"]
            self.v_prompt.set(f"{self.cwd}>")

    def _ao_erro(self, codigo: str, mensagem: str) -> None:
        self._escrever(f"[erro {codigo}] {mensagem}\n\n", "erro")
