"""Aba Processos — RF11 (listar processos e encerrar por PID)."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Dict, List

COLUNAS = (("pid", "PID", 70, "e"), ("nome", "Nome", 220, "w"), ("usuario", "Usuário", 180, "w"),
           ("cpu", "CPU %", 70, "e"), ("memoria_mb", "Memória (MB)", 110, "e"), ("status", "Estado", 90, "w"),
           ("iniciado", "Iniciado em", 150, "w"))


class AbaProcessos(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=6)
        self.painel = painel
        self._dados: List[Dict[str, Any]] = []
        self._ordem = ("cpu", True)

        barra = ttk.Frame(self)
        barra.pack(fill="x")
        ttk.Button(barra, text="Atualizar lista", command=self.atualizar).pack(side="left")
        ttk.Label(barra, text="Filtrar por nome:").pack(side="left", padx=(12, 4))
        self.v_filtro = tk.StringVar()
        self.v_filtro.trace_add("write", lambda *_: self._preencher())
        ttk.Entry(barra, textvariable=self.v_filtro, width=24).pack(side="left")
        self.v_info = tk.StringVar()
        ttk.Label(barra, textvariable=self.v_info, foreground="#555").pack(side="right")

        quadro = ttk.Frame(self)
        quadro.pack(fill="both", expand=True, pady=6)
        self.arvore = ttk.Treeview(quadro, columns=[c[0] for c in COLUNAS], show="headings", selectmode="browse")
        for chave, titulo, largura, ancora in COLUNAS:
            self.arvore.heading(chave, text=titulo, command=lambda c=chave: self._ordenar(c))
            self.arvore.column(chave, width=largura, anchor=ancora)
        rolagem = ttk.Scrollbar(quadro, orient="vertical", command=self.arvore.yview)
        self.arvore.configure(yscrollcommand=rolagem.set)
        self.arvore.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")

        acoes = ttk.Frame(self)
        acoes.pack(fill="x")
        ttk.Button(acoes, text="Encerrar processo (terminate)", command=lambda: self.encerrar(False)).pack(side="left")
        ttk.Button(acoes, text="Forçar encerramento (kill)", command=lambda: self.encerrar(True)).pack(side="left", padx=6)

    def atualizar(self) -> None:
        self.v_info.set("carregando…")
        self.painel.pedir("PROCESSOS", ok=self._ao_receber,
                          erro=lambda c, m: self.v_info.set(f"erro {c}: {m}"))

    def _ao_receber(self, d: Dict[str, Any]) -> None:
        self._dados = d.get("processos", [])
        self._preencher()

    def _ordenar(self, coluna: str) -> None:
        atual, desc = self._ordem
        self._ordem = (coluna, not desc if atual == coluna else coluna in ("cpu", "memoria_mb"))
        self._preencher()

    def _preencher(self) -> None:
        filtro = self.v_filtro.get().lower().strip()
        coluna, desc = self._ordem
        linhas = [p for p in self._dados if filtro in str(p.get("nome", "")).lower()]
        linhas.sort(key=lambda p: (p.get(coluna) is None, p.get(coluna) if p.get(coluna) is not None else 0)
                    if coluna in ("pid", "cpu", "memoria_mb") else str(p.get(coluna) or "").lower(), reverse=desc)
        self.arvore.delete(*self.arvore.get_children())
        for p in linhas:
            valores = ["" if p.get(c[0]) is None else p.get(c[0]) for c in COLUNAS]
            self.arvore.insert("", "end", iid=str(p["pid"]), values=valores)
        self.v_info.set(f"{len(linhas)} de {len(self._dados)} processos")

    def encerrar(self, forcar: bool) -> None:
        selecao = self.arvore.selection()
        if not selecao:
            messagebox.showinfo("Processos", "Selecione um processo da lista.", parent=self)
            return
        pid = int(selecao[0])
        nome = next((p["nome"] for p in self._dados if p["pid"] == pid), "?")
        if not messagebox.askyesno("Confirmar", f"Encerrar '{nome}' (PID {pid}) na máquina do agente?"
                                   + ("\n\nModo forçado (kill)." if forcar else ""), parent=self):
            return

        def ok(d: Dict[str, Any]) -> None:
            estado = "encerrado" if d.get("encerrado") else "sinal enviado (ainda não terminou)"
            self.painel.app.status(f"Processo {d.get('nome')} (PID {d.get('pid')}): {estado}.")
            self.atualizar()

        self.painel.pedir("KILL", {"pid": pid, "forcar": forcar}, ok=ok,
                          erro=lambda c, m: messagebox.showerror("Não foi possível encerrar", f"{c}: {m}", parent=self))
