"""Janela principal do controlador: lista de agentes (RF12) + painel do agente selecionado + log."""
from __future__ import annotations

import json
import logging
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, simpledialog, ttk
from typing import Any, Dict, Optional

from comum import NOME_PROJETO
from comum.protocolo import PORTA_PADRAO
from comum.registro import RAIZ_PROJETO

from controlador.conexao import ConexaoAgente, ErroConexao
from controlador.gui.dialogos import DialogoConexao
from controlador.gui.painel import PainelAgente

ARQUIVO_CONFIG = RAIZ_PROJETO / "config_controlador.json"
# Ações de alto volume: vão para o arquivo de log, mas não poluem o painel de log da tela.
_SILENCIOSAS = ("acao=MOUSE_MOVE", "acao=PUT_BLOCO", "acao=PING")


class _HandlerTela(logging.Handler):
    def __init__(self, app: "Aplicacao"):
        super().__init__(logging.INFO)
        self.app = app
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            texto = self.format(record)
        except Exception:
            return
        if any(s in texto for s in _SILENCIOSAS):
            return
        self.app.na_gui(self.app._anexar_log, texto, record.levelno)


class Aplicacao(tk.Tk):
    def __init__(self, log: logging.Logger):
        super().__init__()
        self.log = log
        self.title(f"CONTROLADOR — {NOME_PROJETO}")
        self.geometry("1280x820")
        self.minsize(1000, 650)
        self._fila: "queue.Queue" = queue.Queue()
        self._itens: Dict[str, Dict[str, Any]] = {}   # iid da árvore -> {painel, params}
        self._visivel: Optional[str] = None
        self.config_salva = self._ler_config()

        estilo = ttk.Style(self)
        try:
            estilo.theme_use("vista" if sys.platform == "win32" else "clam")
        except tk.TclError:
            pass
        estilo.configure("Treeview", rowheight=22)

        self._montar()
        handler = _HandlerTela(self)
        log.addHandler(handler)
        self.after(30, self._processar_fila)
        self.protocol("WM_DELETE_WINDOW", self._sair)
        self.log.info("Controlador pronto. Clique em \"Conectar a agente…\" para começar.")

    # ============================================================ infraestrutura
    def na_gui(self, funcao, *args) -> None:
        """Agenda ``funcao(*args)`` para rodar na thread da interface (thread-safe)."""
        self._fila.put((funcao, args))

    def _processar_fila(self) -> None:
        try:
            for _ in range(300):
                funcao, args = self._fila.get_nowait()
                try:
                    funcao(*args)
                except tk.TclError:
                    pass
                except Exception:
                    self.log.exception("erro na interface")
        except queue.Empty:
            pass
        self.after(30, self._processar_fila)

    def status(self, texto: str) -> None:
        self.v_status.set(texto)

    def _ler_config(self) -> Dict[str, Any]:
        try:
            return json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _salvar_config(self, host: str, porta: int, tls: bool) -> None:
        self.config_salva = {"host": host, "porta": porta, "tls": tls}  # a senha nunca é salva
        try:
            ARQUIVO_CONFIG.write_text(json.dumps(self.config_salva), encoding="utf-8")
        except OSError:
            pass

    # ===================================================================== layout
    def _montar(self) -> None:
        barra = ttk.Frame(self, padding=(8, 6))
        barra.pack(fill="x")
        ttk.Button(barra, text="+ Conectar a agente…", command=self.conectar).pack(side="left")
        ttk.Button(barra, text="Desconectar", command=self.desconectar).pack(side="left", padx=(6, 0))
        ttk.Button(barra, text="Reconectar", command=self.reconectar).pack(side="left", padx=(6, 0))
        ttk.Button(barra, text="Remover da lista", command=self.remover).pack(side="left", padx=(6, 0))
        ttk.Separator(barra, orient="vertical").pack(side="left", fill="y", padx=10)
        ttk.Button(barra, text="Executar comando em TODOS os agentes…",
                   command=self.executar_em_todos).pack(side="left")
        ttk.Label(barra, text="Uso apenas em máquinas próprias/do laboratório, com consentimento.",
                  foreground="#8a5a00").pack(side="right")

        vertical = ttk.PanedWindow(self, orient="vertical")
        vertical.pack(fill="both", expand=True, padx=8)
        horizontal = ttk.PanedWindow(vertical, orient="horizontal")
        vertical.add(horizontal, weight=5)

        esquerda = ttk.Frame(horizontal, padding=(0, 0, 6, 0))
        ttk.Label(esquerda, text="Agentes", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.arvore = ttk.Treeview(esquerda, columns=("estado",), show="tree headings", selectmode="browse")
        self.arvore.heading("#0", text="Agente")
        self.arvore.heading("estado", text="Estado")
        self.arvore.column("#0", width=190)
        self.arvore.column("estado", width=100)
        self.arvore.pack(fill="both", expand=True)
        self.arvore.tag_configure("conectado", foreground="#1b5e20")
        self.arvore.tag_configure("desconectado", foreground="#b00020")
        self.arvore.tag_configure("conectando", foreground="#8a5a00")
        self.arvore.bind("<<TreeviewSelect>>", lambda _e: self._mostrar_selecionado())
        horizontal.add(esquerda, weight=1)

        self.area = ttk.Frame(horizontal)
        self.placeholder = ttk.Label(self.area, justify="center", anchor="center", foreground="#555",
                                     font=("Segoe UI", 11),
                                     text="Nenhum agente selecionado.\n\nNa máquina a ser controlada, abra o "
                                          "agente (iniciar_agente).\nDepois clique em \"+ Conectar a agente…\" "
                                          "e use o IP, a porta e a senha mostrados lá.")
        self.placeholder.pack(fill="both", expand=True)
        horizontal.add(self.area, weight=5)

        quadro_log = ttk.LabelFrame(vertical, text=" Log do controlador (também gravado em logs/) ", padding=4)
        self.txt_log = scrolledtext.ScrolledText(quadro_log, height=7, state="disabled", font=("Consolas", 9),
                                                 wrap="none")
        self.txt_log.pack(fill="both", expand=True)
        self.txt_log.tag_configure("aviso", foreground="#b00020")
        vertical.add(quadro_log, weight=1)

        self.v_status = tk.StringVar(value="Pronto.")
        ttk.Label(self, textvariable=self.v_status, relief="sunken", anchor="w", padding=(6, 2)).pack(fill="x")

    def _anexar_log(self, texto: str, nivel: int) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", texto + "\n", ("aviso",) if nivel >= logging.WARNING else ())
        linhas = int(self.txt_log.index("end-1c").split(".")[0])
        if linhas > 2000:
            self.txt_log.delete("1.0", f"{linhas - 2000}.0")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    # ================================================================ agentes
    def _selecionado(self) -> Optional[str]:
        selecao = self.arvore.selection()
        return selecao[0] if selecao else None

    def _mostrar_selecionado(self) -> None:
        iid = self._selecionado()
        painel = self._itens.get(iid, {}).get("painel") if iid else None
        if self._visivel and self._visivel in self._itens:
            atual = self._itens[self._visivel].get("painel")
            if atual is not None and atual is not painel:
                atual.pack_forget()
        if painel is None:
            self.placeholder.pack(fill="both", expand=True)
            self._visivel = None
            return
        self.placeholder.pack_forget()
        painel.pack(fill="both", expand=True)
        self._visivel = iid

    def _definir_estado(self, iid: str, estado: str, texto: Optional[str] = None) -> None:
        if not self.arvore.exists(iid):
            return
        if texto:
            self.arvore.item(iid, text=texto)
        self.arvore.item(iid, values=(estado,), tags=(estado,))

    def conectar(self) -> None:
        cfg = self.config_salva
        dialogo = DialogoConexao(self, host=cfg.get("host", ""), porta=cfg.get("porta", PORTA_PADRAO),
                                 tls=cfg.get("tls", True))
        if not dialogo.resultado:
            return
        params = dialogo.resultado
        self._salvar_config(params["host"], params["porta"], params["tls"])
        iid = self.arvore.insert("", "end", text=f"{params['host']}:{params['porta']}", values=("conectando",),
                                 tags=("conectando",))
        self._itens[iid] = {"painel": None, "params": params}
        self.status(f"Conectando a {params['host']}:{params['porta']}… (aguardando 'Permitir' na máquina do agente)")
        self._conectar_em_segundo_plano(iid, params)

    def _conectar_em_segundo_plano(self, iid: str, params: Dict[str, Any]) -> None:
        def trabalho() -> None:
            conexao = ConexaoAgente(params["host"], params["porta"], params["senha"], params["tls"], log=self.log)
            conexao.ao_desconectar = lambda motivo: self.na_gui(self._ao_desconectar, iid, conexao, motivo)
            try:
                conexao.conectar()
            except ErroConexao as exc:
                self.log.warning("Falha ao conectar em %s:%s: %s", params["host"], params["porta"], exc)
                self.na_gui(self._falha_conexao, iid, str(exc))
                return
            self.na_gui(self._conectado, iid, conexao)

        threading.Thread(target=trabalho, name="conectando", daemon=True).start()

    def _conectado(self, iid: str, conexao: ConexaoAgente) -> None:
        item = self._itens.get(iid)
        if item is None:  # removido da lista enquanto conectava
            conexao.fechar()
            return
        if item["painel"] is None:
            item["painel"] = PainelAgente(self.area, self, conexao)
        else:
            item["painel"].trocar_conexao(conexao)
        self._definir_estado(iid, "conectado", conexao.rotulo)
        self.status(f"Conectado a {conexao.rotulo}.")
        self.arvore.selection_set(iid)
        self._mostrar_selecionado()

    def _falha_conexao(self, iid: str, mensagem: str) -> None:
        item = self._itens.get(iid)
        if item is not None and item["painel"] is None:
            self.arvore.delete(iid)
            self._itens.pop(iid, None)
        elif item is not None:
            self._definir_estado(iid, "desconectado")
        self.status("Falha na conexão.")
        messagebox.showerror("Não foi possível conectar", mensagem, parent=self)

    def _ao_desconectar(self, iid: str, conexao: ConexaoAgente, motivo: str) -> None:
        item = self._itens.get(iid)
        if item is None or item["painel"] is None or item["painel"].conexao is not conexao:
            return
        self._definir_estado(iid, "desconectado")
        item["painel"].ao_desconectar(motivo)
        self.status(f"{conexao.rotulo}: desconectado — {motivo}")
        if "operador" not in motivo:
            messagebox.showwarning("Agente desconectado", f"{conexao.rotulo}\n\n{motivo}", parent=self)

    def desconectar(self) -> None:
        iid = self._selecionado()
        item = self._itens.get(iid) if iid else None
        if not item or item["painel"] is None or not item["painel"].conexao.conectada:
            return
        item["painel"].conexao.fechar()

    def reconectar(self) -> None:
        iid = self._selecionado()
        item = self._itens.get(iid) if iid else None
        if not item or (item["painel"] is not None and item["painel"].conexao.conectada):
            return
        self._definir_estado(iid, "conectando")
        self.status("Reconectando… (aguardando 'Permitir' na máquina do agente)")
        self._conectar_em_segundo_plano(iid, item["params"])

    def remover(self) -> None:
        iid = self._selecionado()
        if not iid:
            return
        item = self._itens.pop(iid, None)
        if item and item["painel"] is not None:
            if item["painel"].conexao.conectada:
                item["painel"].conexao.fechar()
            item["painel"].destroy()
        self.arvore.delete(iid)
        self._visivel = None
        self._mostrar_selecionado()

    def executar_em_todos(self) -> None:
        paineis = [i["painel"] for i in self._itens.values() if i["painel"] is not None and i["painel"].conexao.conectada]
        if not paineis:
            messagebox.showinfo("Nenhum agente", "Não há agentes conectados.", parent=self)
            return
        cmd = simpledialog.askstring("Executar em todos",
                                     f"Comando a executar nos {len(paineis)} agente(s) conectado(s):", parent=self)
        if cmd and cmd.strip():
            for painel in paineis:
                painel.aba_terminal.executar(cmd.strip())
            self.status(f"Comando enviado para {len(paineis)} agente(s). Veja a aba Terminal de cada um.")

    def _sair(self) -> None:
        for item in self._itens.values():
            if item["painel"] is not None and item["painel"].conexao.conectada:
                item["painel"].conexao.fechar()
        self.destroy()
