"""Aba Arquivos — RF4 (listar/navegar, atributos) e RF5 (download/upload com SHA-256)."""
from __future__ import annotations

import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, Optional

from comum.util import formatar_bytes

from controlador.transferencias import baixar_arquivo, enviar_arquivo

_NOMES_TIPO = {"diretorio": "pasta", "arquivo": "arquivo", "link": "atalho/link", "desconhecido": "?"}


class AbaArquivos(ttk.Frame):
    def __init__(self, mestre, painel):
        super().__init__(mestre, padding=6)
        self.painel = painel
        self.caminho_atual: Optional[str] = None
        self.pai: Optional[str] = None
        self._entradas: Dict[str, Dict[str, Any]] = {}
        self._transferindo = False

        barra = ttk.Frame(self)
        barra.pack(fill="x")
        ttk.Label(barra, text="Unidade:").pack(side="left")
        self.v_raiz = tk.StringVar()
        self.cb_raiz = ttk.Combobox(barra, textvariable=self.v_raiz, width=10, state="readonly")
        self.cb_raiz.pack(side="left", padx=(4, 8))
        self.cb_raiz.bind("<<ComboboxSelected>>", lambda _e: self.listar(self.v_raiz.get()))
        ttk.Button(barra, text="↑ Acima", command=self.subir).pack(side="left")
        ttk.Button(barra, text="⟳ Atualizar", command=lambda: self.listar(self.caminho_atual or "")).pack(side="left", padx=4)
        ttk.Button(barra, text="Pasta pessoal", command=lambda: self.listar("~")).pack(side="left")
        self.v_caminho = tk.StringVar()
        entrada = ttk.Entry(barra, textvariable=self.v_caminho)
        entrada.pack(side="left", fill="x", expand=True, padx=6)
        entrada.bind("<Return>", lambda _e: self.listar(self.v_caminho.get()))
        ttk.Button(barra, text="Ir", command=lambda: self.listar(self.v_caminho.get())).pack(side="left")
        self.v_ocultos = tk.BooleanVar(value=True)
        ttk.Checkbutton(barra, text="ocultos", variable=self.v_ocultos,
                        command=lambda: self.listar(self.caminho_atual or "")).pack(side="left", padx=(6, 0))

        quadro = ttk.Frame(self)
        quadro.pack(fill="both", expand=True, pady=6)
        colunas = ("tipo", "tamanho", "modificado", "permissoes")
        self.arvore = ttk.Treeview(quadro, columns=colunas, show="tree headings", selectmode="browse")
        self.arvore.heading("#0", text="Nome")
        self.arvore.column("#0", width=360)
        for c, titulo, largura, ancora in (("tipo", "Tipo", 90, "w"), ("tamanho", "Tamanho", 100, "e"),
                                           ("modificado", "Modificado em", 150, "w"),
                                           ("permissoes", "Permissões / atributos", 170, "w")):
            self.arvore.heading(c, text=titulo)
            self.arvore.column(c, width=largura, anchor=ancora)
        self.arvore.tag_configure("pasta", foreground="#0d47a1", font=("Segoe UI", 9, "bold"))
        self.arvore.tag_configure("oculto", foreground="#888")
        rolagem = ttk.Scrollbar(quadro, orient="vertical", command=self.arvore.yview)
        self.arvore.configure(yscrollcommand=rolagem.set)
        self.arvore.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")
        self.arvore.bind("<Double-1>", lambda _e: self._abrir())
        self.arvore.bind("<Return>", lambda _e: self._abrir())
        self.arvore.bind("<BackSpace>", lambda _e: self.subir())

        acoes = ttk.Frame(self)
        acoes.pack(fill="x")
        self.b_baixar = ttk.Button(acoes, text="⬇ Baixar arquivo…", command=self.baixar)
        self.b_baixar.pack(side="left")
        self.b_enviar = ttk.Button(acoes, text="⬆ Enviar arquivo para esta pasta…", command=self.enviar)
        self.b_enviar.pack(side="left", padx=6)
        ttk.Button(acoes, text="Propriedades", command=lambda: self.propriedades(False)).pack(side="left")
        ttk.Button(acoes, text="Calcular SHA-256", command=lambda: self.propriedades(True)).pack(side="left", padx=6)
        self.v_progresso = tk.DoubleVar()
        self.v_info = tk.StringVar(value="")
        ttk.Label(acoes, textvariable=self.v_info).pack(side="right")
        ttk.Progressbar(acoes, variable=self.v_progresso, maximum=100, length=220).pack(side="right", padx=6)

    # ------------------------------------------------------------- navegação
    def listar(self, caminho: str) -> None:
        self.v_info.set("listando…")
        self.painel.pedir("LS", {"caminho": caminho, "ocultos": self.v_ocultos.get()},
                          ok=self._mostrar, erro=self._erro_lista)

    def subir(self) -> None:
        if self.pai:
            self.listar(self.pai)

    def _erro_lista(self, codigo: str, mensagem: str) -> None:
        self.v_info.set("")
        messagebox.showerror("Não foi possível listar", f"{codigo}: {mensagem}", parent=self)

    def _mostrar(self, d: Dict[str, Any]) -> None:
        self.caminho_atual, self.pai = d["caminho"], d.get("pai")
        self.v_caminho.set(self.caminho_atual)
        raizes = d.get("raizes") or []
        self.cb_raiz.configure(values=raizes)
        atual = next((r for r in raizes if self.caminho_atual.lower().startswith(r.lower())), "")
        self.v_raiz.set(atual)
        self.arvore.delete(*self.arvore.get_children())
        self._entradas.clear()
        for e in d.get("entradas", []):
            permissoes = e.get("permissoes", "")
            if e.get("atributos"):
                permissoes += f"  [{e['atributos']}]"
            tags = ["pasta"] if e["tipo"] == "diretorio" else []
            if e.get("oculto"):
                tags.append("oculto")
            iid = self.arvore.insert("", "end", text=e["nome"], tags=tags, values=(
                _NOMES_TIPO.get(e["tipo"], e["tipo"]),
                "" if e.get("tamanho") is None else formatar_bytes(e["tamanho"]),
                e.get("modificado", ""), permissoes))
            self._entradas[iid] = e
        extra = " (lista truncada)" if d.get("truncado") else ""
        self.v_info.set(f"{len(self._entradas)} itens{extra}")

    def _selecionado(self) -> Optional[Dict[str, Any]]:
        selecao = self.arvore.selection()
        return self._entradas.get(selecao[0]) if selecao else None

    def _abrir(self) -> None:
        e = self._selecionado()
        if not e:
            return
        if e["tipo"] == "diretorio":
            self.listar(e["caminho"])
        else:
            self.baixar()

    # ---------------------------------------------------------- propriedades
    def propriedades(self, com_hash: bool) -> None:
        e = self._selecionado()
        if not e:
            messagebox.showinfo("Propriedades", "Selecione um item da lista.", parent=self)
            return
        if com_hash and e["tipo"] == "diretorio":
            messagebox.showinfo("SHA-256", "Escolha um arquivo, não uma pasta.", parent=self)
            return
        self.v_info.set("consultando…")
        self.painel.pedir("STAT", {"caminho": e["caminho"], "hash": com_hash}, ok=self._mostrar_propriedades,
                          erro=self._erro_lista)

    def _mostrar_propriedades(self, d: Dict[str, Any]) -> None:
        self.v_info.set("")
        rotulos = [("caminho", "Caminho"), ("tipo", "Tipo"), ("tamanho", "Tamanho (bytes)"),
                   ("permissoes", "Permissões"), ("modo_octal", "Modo (octal)"), ("atributos", "Atributos (RHSA)"),
                   ("dono", "Dono"), ("grupo", "Grupo"), ("uid", "UID"), ("gid", "GID"), ("criado", "Criado em"),
                   ("modificado", "Modificado em"), ("acessado", "Acessado em"),
                   ("metadados_alterados", "Metadados alterados em"), ("inode", "Inode / índice"),
                   ("dispositivo", "Dispositivo"), ("links_rigidos", "Links rígidos"), ("sha256", "SHA-256")]
        texto = "\n".join(f"{titulo}: {d[chave]}" for chave, titulo in rotulos if chave in d)
        messagebox.showinfo(f"Propriedades — {d.get('nome', '')}", texto, parent=self)

    # --------------------------------------------------------- transferências
    def _progresso(self, feitos: int, total: Optional[int]) -> None:
        if total:
            self.v_progresso.set(100.0 * feitos / total)
            self.v_info.set(f"{formatar_bytes(feitos)} de {formatar_bytes(total)}")
        else:
            self.v_info.set(formatar_bytes(feitos))

    def _iniciar_transferencia(self) -> bool:
        if self._transferindo:
            messagebox.showinfo("Aguarde", "Já existe uma transferência em andamento.", parent=self)
            return False
        self._transferindo = True
        self.b_baixar.configure(state="disabled")
        self.b_enviar.configure(state="disabled")
        self.v_progresso.set(0)
        return True

    def _fim_transferencia(self) -> None:
        self._transferindo = False
        self.b_baixar.configure(state="normal")
        self.b_enviar.configure(state="normal")

    def baixar(self) -> None:
        e = self._selecionado()
        if not e or e["tipo"] == "diretorio":
            messagebox.showinfo("Baixar", "Selecione um ARQUIVO na lista.", parent=self)
            return
        destino = filedialog.asksaveasfilename(parent=self, title="Salvar arquivo baixado como…",
                                               initialfile=e["nome"])
        if not destino or not self._iniciar_transferencia():
            return
        conexao, inicio = self.painel.conexao, time.monotonic()
        progresso = lambda feitos, total: self.painel.app.na_gui(self._progresso, feitos, total)
        self.painel.tarefa(lambda: baixar_arquivo(conexao, e["caminho"], destino, progresso),
                           lambda r: self._baixado(r, time.monotonic() - inicio), self._falhou)

    def _baixado(self, r: Dict[str, Any], segundos: float) -> None:
        self._fim_transferencia()
        self.v_progresso.set(100)
        velocidade = formatar_bytes(r["tamanho"] / max(segundos, 0.001)) + "/s"
        self.v_info.set(f"download OK ({velocidade})")
        messagebox.showinfo("Download concluído e verificado",
                            f"Arquivo salvo em:\n{r['local']}\n\nTamanho: {formatar_bytes(r['tamanho'])}\n"
                            f"SHA-256 conferido (agente = local):\n{r['sha256']}", parent=self)

    def enviar(self) -> None:
        if not self.caminho_atual:
            return
        origem = filedialog.askopenfilename(parent=self, title="Escolha o arquivo a enviar para o agente")
        if not origem:
            return
        nome = os.path.basename(origem)
        sobrescrever = False
        if any(e["nome"] == nome for e in self._entradas.values()):
            if not messagebox.askyesno("Arquivo já existe", f"'{nome}' já existe nesta pasta do agente. "
                                       "Substituir?", parent=self):
                return
            sobrescrever = True
        if not self._iniciar_transferencia():
            return
        conexao, pasta, inicio = self.painel.conexao, self.caminho_atual, time.monotonic()
        progresso = lambda feitos, total: self.painel.app.na_gui(self._progresso, feitos, total)
        self.painel.tarefa(lambda: enviar_arquivo(conexao, origem, pasta, sobrescrever, progresso),
                           lambda r: self._enviado(r, time.monotonic() - inicio), self._falhou)

    def _enviado(self, r: Dict[str, Any], segundos: float) -> None:
        self._fim_transferencia()
        self.v_progresso.set(100)
        velocidade = formatar_bytes(r["tamanho"] / max(segundos, 0.001)) + "/s"
        self.listar(self.caminho_atual or "")
        messagebox.showinfo("Upload concluído e verificado",
                            f"Gravado no agente em:\n{r['caminho']}\n\nTamanho: {formatar_bytes(r['tamanho'])} "
                            f"({velocidade})\nSHA-256 conferido pelo agente:\n{r['sha256']}", parent=self)

    def _falhou(self, exc: Exception) -> None:
        self._fim_transferencia()
        self.v_info.set("falhou")
        mensagem = getattr(exc, "mensagem", None) or str(exc)
        codigo = getattr(exc, "codigo", exc.__class__.__name__)
        messagebox.showerror("Transferência falhou", f"{codigo}: {mensagem}", parent=self)
