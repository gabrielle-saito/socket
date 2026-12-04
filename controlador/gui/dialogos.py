"""Diálogo de conexão a um agente."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Dict, Optional

from comum.protocolo import PORTA_PADRAO


class DialogoConexao(tk.Toplevel):
    def __init__(self, mestre, host: str = "", porta: int = PORTA_PADRAO, tls: bool = True):
        super().__init__(mestre)
        self.title("Conectar a um agente")
        self.resizable(False, False)
        self.transient(mestre)
        self.resultado: Optional[Dict[str, Any]] = None

        corpo = ttk.Frame(self, padding=16)
        corpo.pack(fill="both", expand=True)
        ttk.Label(corpo, wraplength=380, justify="left",
                  text="Use os dados exibidos na janela do AGENTE (a máquina que será controlada): "
                       "endereço IP, porta e senha da sessão.").grid(row=0, column=0, columnspan=2,
                                                                      sticky="w", pady=(0, 12))
        self.v_host = tk.StringVar(value=host)
        self.v_porta = tk.StringVar(value=str(porta))
        self.v_senha = tk.StringVar()
        self.v_tls = tk.BooleanVar(value=tls)
        self.v_mostrar = tk.BooleanVar(value=False)

        ttk.Label(corpo, text="Endereço IP do agente:").grid(row=1, column=0, sticky="w", pady=3)
        e_host = ttk.Entry(corpo, textvariable=self.v_host, width=30)
        e_host.grid(row=1, column=1, sticky="ew", pady=3)
        ttk.Label(corpo, text="Porta:").grid(row=2, column=0, sticky="w", pady=3)
        ttk.Entry(corpo, textvariable=self.v_porta, width=8).grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(corpo, text="Senha da sessão:").grid(row=3, column=0, sticky="w", pady=3)
        self.e_senha = ttk.Entry(corpo, textvariable=self.v_senha, show="•", width=30)
        self.e_senha.grid(row=3, column=1, sticky="ew", pady=3)
        ttk.Checkbutton(corpo, text="mostrar senha", variable=self.v_mostrar,
                        command=self._alternar_senha).grid(row=4, column=1, sticky="w")
        ttk.Checkbutton(corpo, text="Cifrar o canal com TLS (recomendado)",
                        variable=self.v_tls).grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(corpo, foreground="#666", wraplength=380, justify="left",
                  text="Ao conectar, a pessoa na máquina do agente precisa clicar em \"Permitir\".").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

        botoes = ttk.Frame(corpo)
        botoes.grid(row=7, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(botoes, text="Cancelar", command=self.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(botoes, text="Conectar", command=self._confirmar).pack(side="right")

        self.bind("<Return>", lambda _e: self._confirmar())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        x = mestre.winfo_rootx() + (mestre.winfo_width() - self.winfo_reqwidth()) // 2
        y = mestre.winfo_rooty() + (mestre.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        (self.e_senha if host else e_host).focus_set()
        try:
            self.wait_visibility()  # no Linux, grab_set falha se a janela ainda não apareceu
            self.grab_set()
        except tk.TclError:
            pass
        self.wait_window(self)

    def _alternar_senha(self) -> None:
        self.e_senha.configure(show="" if self.v_mostrar.get() else "•")

    def _confirmar(self) -> None:
        host = self.v_host.get().strip()
        senha = self.v_senha.get().strip()
        try:
            porta = int(self.v_porta.get())
            if not 1 <= porta <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("Porta inválida", "Informe uma porta entre 1 e 65535.", parent=self)
            return
        if not host:
            messagebox.showerror("Endereço vazio", "Informe o IP do agente (aparece na janela do agente).",
                                 parent=self)
            return
        if not senha:
            messagebox.showerror("Senha vazia", "Informe a senha exibida na janela do agente.", parent=self)
            return
        self.resultado = {"host": host, "porta": porta, "senha": senha, "tls": self.v_tls.get()}
        self.destroy()
