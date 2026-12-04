"""RF5 no lado do controlador: download e upload em blocos com SHA-256.

Funções BLOQUEANTES: chame-as numa thread de trabalho, nunca na thread da
interface. O progresso é informado por callback (bytes feitos, total).
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from comum.protocolo import TAMANHO_BLOCO, ErroAcao, b64, de_b64

from controlador.conexao import ConexaoAgente, ErroConexao

Progresso = Optional[Callable[[int, Optional[int]], None]]


def baixar_arquivo(conexao: ConexaoAgente, remoto: str, local: str, progresso: Progresso = None) -> Dict[str, Any]:
    """GET: recebe os blocos (respostas parciais), grava em .parcial e confere o SHA-256."""
    destino = Path(local)
    temporario = destino.with_name(destino.name + ".parcial")
    h = hashlib.sha256()
    estado: Dict[str, Any] = {"total": None, "recebido": 0, "erro": None}
    arquivo = open(temporario, "wb")

    def ao_parcial(dados: Dict[str, Any]) -> None:
        if estado["erro"]:
            return
        try:
            if dados.get("etapa") == "inicio":
                estado["total"] = dados.get("tamanho")
            elif dados.get("etapa") == "bloco":
                if dados.get("offset") != estado["recebido"]:
                    estado["erro"] = "bloco fora de ordem"
                    return
                bloco = de_b64(dados.get("dados", ""))
                arquivo.write(bloco)
                h.update(bloco)
                estado["recebido"] += len(bloco)
            if progresso:
                progresso(estado["recebido"], estado["total"])
        except (OSError, ErroAcao) as exc:
            estado["erro"] = f"falha gravando o arquivo local: {exc}"

    try:
        final = conexao.requisitar("GET", {"caminho": remoto}, timeout=60, ao_parcial=ao_parcial)
    except BaseException:
        arquivo.close()
        temporario.unlink(missing_ok=True)
        raise
    arquivo.close()
    calculado = h.hexdigest()
    if estado["erro"]:
        temporario.unlink(missing_ok=True)
        raise ErroAcao("INTEGRIDADE", estado["erro"])
    if final.get("tamanho") != estado["recebido"] or final.get("sha256") != calculado:
        temporario.unlink(missing_ok=True)
        raise ErroAcao("INTEGRIDADE", f"SHA-256 não confere — agente: {final.get('sha256')} / "
                                      f"recebido: {calculado}. Arquivo descartado.")
    os.replace(temporario, destino)
    return {"local": str(destino), "remoto": final.get("caminho", remoto), "tamanho": estado["recebido"],
            "sha256": calculado}


def enviar_arquivo(conexao: ConexaoAgente, local: str, diretorio_remoto: str, sobrescrever: bool = False,
                   progresso: Progresso = None, janela: int = 8, nome_remoto: Optional[str] = None) -> Dict[str, Any]:
    """PUT → PUT_BLOCO (até ``janela`` blocos em voo) → PUT_FIM com SHA-256."""
    origem = Path(local)
    tamanho = origem.stat().st_size
    inicio = conexao.requisitar("PUT", {"diretorio": diretorio_remoto, "nome": nome_remoto or origem.name,
                                        "tamanho": tamanho, "sobrescrever": sobrescrever})
    tid = inicio["transferencia"]
    h = hashlib.sha256()
    vagas = threading.Semaphore(janela)
    erros: List[Dict[str, Any]] = []
    confirmados = [0]
    trava = threading.Lock()

    def ao_responder(resposta: Dict[str, Any]) -> None:
        if resposta.get("status") == "erro":
            erros.append(resposta.get("erro") or {"codigo": "ERRO", "mensagem": "falha no bloco"})
        else:
            with trava:
                confirmados[0] = max(confirmados[0], resposta.get("dados", {}).get("recebido", 0))
            if progresso:
                progresso(confirmados[0], tamanho)
        vagas.release()

    try:
        enviados = 0
        with open(origem, "rb") as f:
            while not erros:
                bloco = f.read(TAMANHO_BLOCO)
                if not bloco:
                    break
                h.update(bloco)
                if not vagas.acquire(timeout=60):
                    raise ErroAcao("TIMEOUT", "o agente parou de confirmar os blocos")
                conexao.requisitar_async("PUT_BLOCO", {"transferencia": tid, "offset": enviados, "dados": b64(bloco)},
                                         ao_responder=ao_responder)
                enviados += len(bloco)
        for _ in range(janela):  # espera todas as confirmações pendentes
            if not vagas.acquire(timeout=60):
                raise ErroAcao("TIMEOUT", "o agente parou de confirmar os blocos")
        if erros:
            raise ErroAcao(erros[0].get("codigo", "ERRO"), erros[0].get("mensagem", "falha no envio"))
        if enviados != tamanho:
            raise ErroAcao("INTEGRIDADE", "o arquivo local mudou de tamanho durante o envio")
        final = conexao.requisitar("PUT_FIM", {"transferencia": tid, "sha256": h.hexdigest()}, timeout=120)
    except BaseException:
        try:
            conexao.requisitar_async("PUT_CANCELAR", {"transferencia": tid})
        except ErroConexao:
            pass
        raise
    final["sha256_local"] = h.hexdigest()
    return final
