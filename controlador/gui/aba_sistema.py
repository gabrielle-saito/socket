"""Aba Sistema — RF3 (SO, usuário, hostname, CPU, memória, discos)."""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict

from comum.util import formatar_bytes, formatar_duracao


class AbaSistema(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=8)
        self.painel = painel
        self._pendente = False

        barra = ttk.Frame(self)
        barra.pack(fill="x")
        ttk.Button(barra, text="Atualizar", command=self.atualizar).pack(side="left")
        self.v_auto = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra, text="atualizar sozinho a cada 5 s", variable=self.v_auto,
                        command=self._agendar).pack(side="left", padx=10)
        self.v_hora = tk.StringVar()
        ttk.Label(barra, textvariable=self.v_hora, foreground="#666").pack(side="right")

        medidores = ttk.Frame(self)
        medidores.pack(fill="x", pady=8)
        self.v_cpu, self.v_mem = tk.DoubleVar(), tk.DoubleVar()
        self.v_cpu_txt, self.v_mem_txt = tk.StringVar(value="CPU: —"), tk.StringVar(value="Memória: —")
        for i, (var, txt) in enumerate(((self.v_cpu, self.v_cpu_txt), (self.v_mem, self.v_mem_txt))):
            ttk.Label(medidores, textvariable=txt, width=42).grid(row=i, column=0, sticky="w", pady=2)
            ttk.Progressbar(medidores, variable=var, maximum=100, length=360).grid(row=i, column=1, sticky="w")

        self.texto = tk.Text(self, height=13, font=("Consolas", 10), wrap="word", state="disabled",
                             relief="flat", background="#fafafa")
        self.texto.pack(fill="x")

        ttk.Label(self, text="Discos", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(8, 2))
        colunas = ("montagem", "fs", "total", "usado", "livre", "pct")
        self.discos = ttk.Treeview(self, columns=colunas, show="tree headings", height=5)
        self.discos.heading("#0", text="Dispositivo")
        for c, titulo, largura in zip(colunas, ("Montagem", "Sistema de arquivos", "Total", "Usado", "Livre", "Uso"),
                                      (160, 140, 100, 100, 100, 60)):
            self.discos.heading(c, text=titulo)
            self.discos.column(c, width=largura, anchor="e" if c in ("total", "usado", "livre", "pct") else "w")
        self.discos.pack(fill="both", expand=True)

    def atualizar(self) -> None:
        if self._pendente:
            return
        self._pendente = True
        self.painel.pedir("SYSINFO", ok=self._mostrar, erro=self._erro)

    def _agendar(self) -> None:
        if self.v_auto.get() and self.painel.conexao.conectada:
            self.atualizar()
            self.after(5000, self._agendar)

    def _erro(self, codigo: str, mensagem: str) -> None:
        self._pendente = False
        self.painel.app.status(f"SYSINFO falhou — {codigo}: {mensagem}")

    def _mostrar(self, d: Dict[str, Any]) -> None:
        self._pendente = False
        cpu, mem, so = d.get("cpu", {}), d.get("memoria", {}), d.get("so", {})
        swap = d.get("swap", {})
        self.v_cpu.set(cpu.get("uso_percentual", 0))
        self.v_cpu_txt.set(f"CPU: {cpu.get('uso_percentual', 0):.1f}%  ({cpu.get('nucleos_logicos', '?')} núcleos lógicos)")
        self.v_mem.set(mem.get("percentual", 0))
        self.v_mem_txt.set(f"Memória: {formatar_bytes(mem.get('usada'))} de {formatar_bytes(mem.get('total'))} "
                           f"({mem.get('percentual', 0):.0f}%)")
        rede = ", ".join(f"{r['ip']} ({r['interface']})" for r in d.get("rede", [])) or "—"
        telas = ", ".join(f"#{t['indice']} {t['largura']}x{t['altura']} em ({t['left']},{t['top']})"
                          for t in d.get("telas", [])) or "—"
        freq = f" @ {cpu['frequencia_mhz']} MHz" if cpu.get("frequencia_mhz") else ""
        linhas = [
            f"Máquina (hostname): {d.get('hostname', '?')}",
            f"Usuário logado:     {d.get('usuario', '?')}",
            f"Sistema:            {so.get('sistema', '?')} {so.get('release', '')}  (versão {so.get('versao', '?')})",
            f"Plataforma:         {so.get('plataforma', '?')}  [{so.get('arquitetura', '?')}]",
            f"Processador:        {cpu.get('modelo', '?')} — {cpu.get('nucleos_fisicos', '?')} físicos / "
            f"{cpu.get('nucleos_logicos', '?')} lógicos{freq}",
            f"Uso por núcleo (%): {', '.join(f'{v:.0f}' for v in cpu.get('uso_por_nucleo', []))}",
            f"Swap / paginação:   {formatar_bytes(swap.get('usada'))} de {formatar_bytes(swap.get('total'))}",
            f"Ligado desde:       {d.get('inicializado_em', '?')}  (há {formatar_duracao(d.get('tempo_ligado_s', 0))})",
            f"Rede (IPv4):        {rede}",
            f"Telas:              {telas}",
            f"Processos:          {d.get('total_processos', '?')}   •   PID do agente: {d.get('agente_pid', '?')}"
            f"   •   Python {d.get('python', '?')}",
        ]
        self.texto.configure(state="normal")
        self.texto.delete("1.0", "end")
        self.texto.insert("end", "\n".join(linhas))
        self.texto.configure(state="disabled")
        self.discos.delete(*self.discos.get_children())
        for disco in d.get("discos", []):
            self.discos.insert("", "end", text=disco["dispositivo"], values=(
                disco["ponto_montagem"], disco["sistema_arquivos"], formatar_bytes(disco["total"]),
                formatar_bytes(disco["usado"]), formatar_bytes(disco["livre"]), f"{disco['percentual']:.0f}%"))
        self.v_hora.set(f"atualizado às {time.strftime('%H:%M:%S')}")
