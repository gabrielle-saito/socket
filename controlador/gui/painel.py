"""Painel de UM agente: cabeçalho + abas com cada capacidade."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Dict, Optional

from comum.seguranca import impressao_curta

from controlador.conexao import ConexaoAgente, ErroConexao
from controlador.gui.aba_arquivos import AbaArquivos
from controlador.gui.aba_entrada import AbaEntrada
from controlador.gui.aba_processos import AbaProcessos
from controlador.gui.aba_sistema import AbaSistema
from controlador.gui.aba_tela import AbaTela
from controlador.gui.aba_terminal import AbaTerminal


class PainelAgente(ttk.Frame):
    def __init__(self, mestre, app, conexao: ConexaoAgente):
        super().__init__(mestre)
        self.app = app
        self.conexao = conexao

        cabecalho = ttk.Frame(self, padding=(8, 4))
        cabecalho.pack(fill="x")
        self.v_titulo = tk.StringVar()
        self.v_detalhe = tk.StringVar()
        self.v_estado = tk.StringVar()
        ttk.Label(cabecalho, textvariable=self.v_titulo, font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(cabecalho, textvariable=self.v_detalhe, foreground="#555").pack(anchor="w")
        self.lbl_estado = tk.Label(cabecalho, textvariable=self.v_estado, anchor="w", font=("Segoe UI", 9, "bold"))
        self.lbl_estado.pack(anchor="w")

        self.abas = ttk.Notebook(self)
        self.abas.pack(fill="both", expand=True, padx=4, pady=(2, 4))
        self.aba_terminal = AbaTerminal(self.abas, self)
        self.aba_sistema = AbaSistema(self.abas, self)
        self.aba_arquivos = AbaArquivos(self.abas, self)
        self.aba_entrada = AbaEntrada(self.abas, self)
        self.aba_tela = AbaTela(self.abas, self)
        self.aba_processos = AbaProcessos(self.abas, self)
        self.abas.add(self.aba_terminal, text="  Terminal (EXEC)  ")
        self.abas.add(self.aba_sistema, text="  Sistema  ")
        self.abas.add(self.aba_arquivos, text="  Arquivos  ")
        self.abas.add(self.aba_entrada, text="  Mouse e teclado  ")
        self.abas.add(self.aba_tela, text="  Tela (mini-VNC)  ")
        self.abas.add(self.aba_processos, text="  Processos  ")
        self._ao_conectar()

    # ------------------------------------------------------------------ estado
    def _ao_conectar(self) -> None:
        info = self.conexao.info_agente
        self.v_titulo.set(f"{info.get('nome', '?')}   —   {self.conexao.host}:{self.conexao.porta}")
        if self.conexao.usar_tls:
            canal = f"canal cifrado {self.conexao.versao_tls} • certificado {impressao_curta(self.conexao.impressao or '')}…"
        else:
            canal = "SEM TLS (tráfego em texto claro)"
        self.v_detalhe.set(f"{info.get('so', '?')} • usuário: {info.get('usuario', '?')} • {canal}")
        self.v_estado.set("●  Conectado e autenticado (o agente está exibindo o aviso de controle remoto)")
        self.lbl_estado.configure(fg="#1b5e20")
        self.aba_tela.ao_nova_conexao(self.conexao)
        self.aba_sistema.atualizar()
        self.aba_arquivos.listar("")

    def trocar_conexao(self, nova: ConexaoAgente) -> None:
        self.conexao = nova
        self._ao_conectar()

    def ao_desconectar(self, motivo: str) -> None:
        self.v_estado.set(f"●  DESCONECTADO — {motivo}")
        self.lbl_estado.configure(fg="#b00020")
        self.aba_tela.ao_desconectar()

    # -------------------------------------------------------------- utilidades
    def pedir(self, acao: str, args: Optional[Dict[str, Any]] = None,
              ok: Optional[Callable[[Dict[str, Any]], None]] = None,
              erro: Optional[Callable[[str, str], None]] = None,
              parcial: Optional[Callable[[Dict[str, Any]], None]] = None) -> Optional[str]:
        """Envia um comando sem bloquear e devolve o id; os callbacks rodam na thread da interface."""
        tratar_erro = erro or (lambda codigo, mensagem: self._erro_padrao(acao, codigo, mensagem))
        if not self.conexao.conectada:
            tratar_erro("DESCONECTADO", "o agente está desconectado (use Reconectar)")
            return None

        def ao_responder(resposta: Dict[str, Any]) -> None:
            if resposta.get("status") == "ok":
                if ok:
                    self.app.na_gui(ok, resposta.get("dados") or {})
            else:
                e = resposta.get("erro") or {}
                self.app.na_gui(tratar_erro, e.get("codigo", "ERRO"), e.get("mensagem", ""))

        ao_parcial = (lambda dados: self.app.na_gui(parcial, dados)) if parcial else None
        try:
            return self.conexao.requisitar_async(acao, args, ao_responder, ao_parcial)
        except ErroConexao as exc:
            tratar_erro("DESCONECTADO", str(exc))
            return None

    def tarefa(self, funcao: Callable[[], Any], ao_concluir: Callable[[Any], None],
               ao_falhar: Callable[[Exception], None]) -> None:
        """Roda ``funcao`` numa thread de trabalho (ex.: transferência) e volta para a interface."""
        def executar() -> None:
            try:
                resultado = funcao()
            except Exception as exc:
                self.app.na_gui(ao_falhar, exc)
                return
            self.app.na_gui(ao_concluir, resultado)

        threading.Thread(target=executar, name="tarefa", daemon=True).start()

    def _erro_padrao(self, acao: str, codigo: str, mensagem: str) -> None:
        self.app.status(f"[{self.conexao.rotulo}] {acao} falhou — {codigo}: {mensagem}")
