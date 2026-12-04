"""Indicador VISÍVEL do agente (requisito inviolável da Seção 3).

Janela sempre no topo que:
* mostra "Esta máquina está sob controle remoto — Trabalho de SO" e o endereço
  do controlador enquanto houver sessão (faixa vermelha piscando);
* mostra IP, porta e senha para quem vai se conectar (o dono da máquina decide
  a quem passar a senha);
* lista, em tempo real, cada comando recebido (transparência);
* pede consentimento a cada nova conexão;
* tem o botão de KILL SWITCH. Fechar a janela também encerra o agente: não
  existe agente rodando sem indicador.

Tkinter só pode ser usado pela thread principal. As outras threads (rede)
chamam os métodos públicos abaixo, que apenas colocam tarefas numa fila
consumida pela thread da interface — produtor/consumidor clássico.
"""
from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional, Tuple

AVISO_CONTROLE = "Esta máquina está sob controle remoto — Trabalho de SO"
COR_ALERTA = "#b00020"
COR_ALERTA_2 = "#e53935"
COR_ESPERA = "#8a5a00"
FONTE = "Segoe UI"


class Indicador:
    def __init__(self, *, porta: int, senha: str, impressao: str, ips: List[Tuple[str, str]],
                 atalho: Optional[str], tls: bool, consentimento: bool, arquivo_log: str):
        self.root = tk.Tk()
        self.root.title("AGENTE DE CONTROLE REMOTO — Trabalho de SO (visível)")
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", lambda: self.solicitar_encerramento("janela do indicador fechada"))
        self.root.configure(bg="#f4f4f4")
        self.ao_encerrar: Optional[Callable[[str], None]] = None
        self._fila: "queue.Queue" = queue.Queue()
        self._conectado = False
        self._encerrando = False
        self._piscar_estado = False
        self._ultima_chave: Optional[str] = None
        self._contagem = 0
        self._detalhes_visiveis = True

        # ---- faixa de aviso -------------------------------------------------
        self.faixa = tk.Label(self.root, font=(FONTE, 13, "bold"), fg="white", bg=COR_ESPERA,
                              wraplength=520, justify="center", padx=12, pady=10)
        self.faixa.pack(fill="x")
        self.lbl_estado = tk.Label(self.root, font=(FONTE, 10, "bold"), bg="#f4f4f4", anchor="w",
                                   justify="left", wraplength=520)
        self.lbl_estado.pack(fill="x", padx=10, pady=(6, 2))

        # ---- dados para conexão --------------------------------------------
        self.detalhes = ttk.LabelFrame(self.root, text=" Dados para o controlador se conectar ", padding=8)
        self.detalhes.pack(fill="x", padx=10, pady=4)
        texto_ips = "\n".join(f"{ip}   ({nome})" for ip, nome in ips) or "(nenhuma rede encontrada)"
        linhas = [
            ("Endereço(s) IP:", texto_ips, (FONTE, 10)),
            ("Porta:", str(porta), (FONTE, 10, "bold")),
            ("Senha da sessão:", senha, ("Courier New", 16, "bold")),
            ("Canal:", (f"TLS ativo — certificado {impressao[:23]}…" if tls
                        else "SEM TLS (modo de estudo: tráfego legível na rede)"), (FONTE, 9)),
            ("Confirmação:", "pedida a cada nova conexão" if consentimento
             else "DESLIGADA (--sem-confirmacao)", (FONTE, 9)),
        ]
        for i, (rotulo, valor, fonte) in enumerate(linhas):
            ttk.Label(self.detalhes, text=rotulo).grid(row=i, column=0, sticky="nw", padx=(0, 8), pady=1)
            tk.Label(self.detalhes, text=valor, font=fonte, justify="left", anchor="w").grid(
                row=i, column=1, sticky="w", pady=1)

        # ---- atividade -----------------------------------------------------
        caixa = ttk.LabelFrame(self.root, text=" Atividade recebida (tudo também vai para o log) ", padding=6)
        caixa.pack(fill="both", expand=True, padx=10, pady=4)
        self.lista = tk.Listbox(caixa, height=9, font=("Consolas", 9), activestyle="none")
        barra = ttk.Scrollbar(caixa, orient="vertical", command=self.lista.yview)
        self.lista.configure(yscrollcommand=barra.set)
        self.lista.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")

        self.lbl_tela = tk.Label(self.root, text="Transmissão de tela: inativa", bg="#f4f4f4",
                                 font=(FONTE, 9), anchor="w")
        self.lbl_tela.pack(fill="x", padx=10)
        tk.Label(self.root, text=f"Log: {arquivo_log}", bg="#f4f4f4", fg="#555", font=(FONTE, 8),
                 anchor="w", wraplength=520, justify="left").pack(fill="x", padx=10)

        # ---- botões --------------------------------------------------------
        rodape = tk.Frame(self.root, bg="#f4f4f4")
        rodape.pack(fill="x", padx=10, pady=(6, 4))
        self.btn_detalhes = ttk.Button(rodape, text="Ocultar dados de conexão", command=self._alternar_detalhes)
        self.btn_detalhes.pack(side="left")
        tk.Button(rodape, text="ENCERRAR AGORA (kill switch)", command=lambda: self.solicitar_encerramento(
            "botão ENCERRAR na janela do agente"), bg=COR_ALERTA, fg="white", activebackground="#7f0016",
            activeforeground="white", font=(FONTE, 11, "bold"), padx=12, pady=4, relief="raised").pack(side="right")
        dica = "Fechar esta janela também encerra o agente."
        if atalho:
            dica = f"Atalho de emergência: {atalho}   •   " + dica
        tk.Label(self.root, text=dica, bg="#f4f4f4", fg="#333", font=(FONTE, 9)).pack(pady=(0, 8))

        self._aplicar_estado_espera(porta)
        self.root.bind("<Unmap>", self._ao_minimizar)
        self.root.update_idletasks()
        largura = max(self.root.winfo_reqwidth(), 560)
        x = max(0, self.root.winfo_screenwidth() - largura - 30)
        self.root.geometry(f"+{x}+30")
        self.root.after(100, self._processar_fila)
        self.root.after(700, self._piscar)
        self._porta = porta

    # ===================== API thread-safe (chamada pelas threads de rede) =====
    def _na_gui(self, funcao: Callable, *args) -> None:
        self._fila.put((funcao, args))

    def conectado(self, origem: str, nome: str) -> None:
        self._na_gui(self._ui_conectado, origem, nome)

    def desconectado(self, motivo: str) -> None:
        self._na_gui(self._ui_desconectado, motivo)

    def registrar_comando(self, texto: str, chave_colapsar: Optional[str] = None) -> None:
        self._na_gui(self._ui_registrar, texto, chave_colapsar)

    def registrar_evento(self, texto: str) -> None:
        self._na_gui(self._ui_registrar, f"• {texto}", None)

    def transmissao_tela(self, ativa: bool) -> None:
        self._na_gui(self._ui_tela, ativa)

    def solicitar_encerramento(self, motivo: str) -> None:
        self._na_gui(self._encerrar, motivo)

    def pedir_consentimento(self, origem: str, nome: str, timeout: int) -> bool:
        """Bloqueia a thread de rede até o usuário local responder (ou o tempo acabar)."""
        resposta = threading.Event()
        resultado = {"ok": False}
        self._na_gui(self._ui_consentimento, origem, nome, timeout, resposta, resultado)
        resposta.wait(timeout + 5)
        return resultado["ok"]

    def executar(self) -> None:
        self.root.mainloop()

    # ============================ thread da interface ==========================
    def _processar_fila(self) -> None:
        try:
            for _ in range(200):
                funcao, args = self._fila.get_nowait()
                try:
                    funcao(*args)
                except tk.TclError:
                    pass
        except queue.Empty:
            pass
        if not self._encerrando:
            self.root.after(100, self._processar_fila)

    def _aplicar_estado_espera(self, porta: int) -> None:
        self.faixa.config(text="Agente de controle remoto ATIVO — aguardando conexão\n(Trabalho de SO)",
                          bg=COR_ESPERA)
        self.lbl_estado.config(text=f"Escutando na porta {porta}. Ninguém está controlando esta máquina agora.",
                               fg="#5d4037")

    def _ui_conectado(self, origem: str, nome: str) -> None:
        self._conectado = True
        hora = time.strftime("%H:%M:%S")
        self.faixa.config(text=f"⚠  {AVISO_CONTROLE}\nControlador conectado: {origem}", bg=COR_ALERTA)
        self.lbl_estado.config(text=f"Sessão iniciada às {hora} por '{nome}' ({origem}). "
                                    "Tudo o que ele fizer aparece abaixo.", fg=COR_ALERTA)
        self._ui_registrar(f"• SESSÃO INICIADA por {nome} ({origem})", None)
        if self._detalhes_visiveis:
            self._alternar_detalhes()  # compacta a janela para atrapalhar menos
        self._restaurar()

    def _ui_desconectado(self, motivo: str) -> None:
        self._conectado = False
        self._ui_registrar(f"• SESSÃO ENCERRADA: {motivo}", None)
        self._ui_tela(False)
        self._aplicar_estado_espera(self._porta)
        if not self._detalhes_visiveis:
            self._alternar_detalhes()

    def _ui_registrar(self, texto: str, chave: Optional[str]) -> None:
        hora = time.strftime("%H:%M:%S")
        if chave and chave == self._ultima_chave:
            self._contagem += 1
            self.lista.delete("end")
            self.lista.insert("end", f"{hora}  {texto}  (×{self._contagem})")
        else:
            self._ultima_chave = chave
            self._contagem = 1
            self.lista.insert("end", f"{hora}  {texto}")
        if self.lista.size() > 400:
            self.lista.delete(0)
        self.lista.see("end")

    def _ui_tela(self, ativa: bool) -> None:
        if ativa:
            self.lbl_tela.config(text="Transmissão de tela: ATIVA — o controlador está vendo esta tela",
                                 fg=COR_ALERTA, font=(FONTE, 9, "bold"))
        else:
            self.lbl_tela.config(text="Transmissão de tela: inativa", fg="black", font=(FONTE, 9))

    def _alternar_detalhes(self) -> None:
        if self._detalhes_visiveis:
            self.detalhes.pack_forget()
            self.lista.configure(height=6)
            self.btn_detalhes.config(text="Mostrar dados de conexão")
        else:
            self.detalhes.pack(fill="x", padx=10, pady=4, after=self.lbl_estado)
            self.lista.configure(height=9)
            self.btn_detalhes.config(text="Ocultar dados de conexão")
        self._detalhes_visiveis = not self._detalhes_visiveis

    def _piscar(self) -> None:
        if self._encerrando:
            return
        if self._conectado:
            self._piscar_estado = not self._piscar_estado
            self.faixa.config(bg=COR_ALERTA_2 if self._piscar_estado else COR_ALERTA)
        self.root.after(700, self._piscar)

    def _ao_minimizar(self, evento) -> None:
        # Enquanto houver controle remoto, o aviso não pode sumir da tela.
        if evento.widget is self.root and self._conectado and not self._encerrando:
            self.root.after(300, self._restaurar)

    def _restaurar(self) -> None:
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
        except tk.TclError:
            pass

    def _ui_consentimento(self, origem: str, nome: str, timeout: int,
                          resposta: threading.Event, resultado: dict) -> None:
        if self._encerrando:
            resposta.set()
            return
        janela = tk.Toplevel(self.root)
        janela.title("Pedido de controle remoto — Trabalho de SO")
        janela.attributes("-topmost", True)
        janela.resizable(False, False)
        quadro = ttk.Frame(janela, padding=18)
        quadro.pack(fill="both", expand=True)
        tk.Label(quadro, text="Pedido de controle remoto", font=(FONTE, 14, "bold"), fg=COR_ALERTA).pack(anchor="w")
        tk.Label(quadro, justify="left", wraplength=430, font=(FONTE, 10), text=(
            f"O controlador \"{nome}\" ({origem}) digitou a senha correta e quer controlar ESTA máquina:\n\n"
            "  • executar comandos e ver informações do sistema\n"
            "  • listar, baixar e enviar arquivos\n"
            "  • mover o mouse, clicar e digitar\n"
            "  • ver a tela\n\n"
            "Você autoriza? Você pode encerrar a qualquer momento pelo botão ENCERRAR.")).pack(anchor="w", pady=8)
        lbl_tempo = ttk.Label(quadro, text="")
        lbl_tempo.pack(anchor="w")
        botoes = ttk.Frame(quadro)
        botoes.pack(fill="x", pady=(12, 0))

        def responder(permitir: bool) -> None:
            if resposta.is_set():
                return
            resultado["ok"] = permitir
            resposta.set()
            self._ui_registrar(f"• Pedido de {origem} {'PERMITIDO' if permitir else 'RECUSADO'} pelo usuário", None)
            try:
                janela.destroy()
            except tk.TclError:
                pass

        def contar(restante: int) -> None:
            if resposta.is_set():
                return
            if restante <= 0 or self._encerrando:
                responder(False)
                return
            lbl_tempo.config(text=f"Recusa automática em {restante} s.")
            self.root.after(1000, contar, restante - 1)

        tk.Button(botoes, text="Permitir", command=lambda: responder(True), bg="#2e7d32", fg="white",
                  font=(FONTE, 10, "bold"), padx=14).pack(side="right")
        tk.Button(botoes, text="Recusar", command=lambda: responder(False),
                  font=(FONTE, 10), padx=14).pack(side="right", padx=(0, 8))
        janela.protocol("WM_DELETE_WINDOW", lambda: responder(False))
        janela.update_idletasks()
        x = (janela.winfo_screenwidth() - janela.winfo_reqwidth()) // 2
        y = (janela.winfo_screenheight() - janela.winfo_reqheight()) // 3
        janela.geometry(f"+{x}+{y}")
        janela.lift()
        janela.focus_force()
        janela.bell()
        contar(timeout)

    def _encerrar(self, motivo: str) -> None:
        if self._encerrando:
            return
        self._encerrando = True
        try:
            self.faixa.config(text="Encerrando o agente…", bg="#333")
            self.root.update_idletasks()
        except tk.TclError:
            pass
        if self.ao_encerrar:
            try:
                self.ao_encerrar(motivo)
            except Exception:
                pass
        self.root.after(150, self.root.destroy)
