"""Tabela de ações do agente: ação do protocolo -> (função, faixa de execução).

Faixas de execução (concorrência dentro de uma sessão):

* ``imediato`` — roda na própria thread leitora (só ações instantâneas);
* ``geral``    — pool de threads: um EXEC demorado não trava os demais comandos;
* ``entrada``  — UMA thread: mouse/teclado executam na ordem exata de chegada;
* ``arquivos`` — UMA thread: blocos de upload são gravados em sequência.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional, Tuple

from . import arquivos, comandos, entrada, sistema, tela

ACOES: Dict[str, Tuple[Callable[..., Dict[str, Any]], str]] = {
    "PING": (sistema.ping, "imediato"),
    "SYSINFO": (sistema.sysinfo, "geral"),
    "PROCESSOS": (sistema.processos, "geral"),
    "KILL": (sistema.encerrar_processo, "geral"),
    "EXEC": (comandos.executar, "geral"),
    "LS": (arquivos.listar, "geral"),
    "STAT": (arquivos.atributos, "geral"),
    "GET": (arquivos.baixar, "geral"),
    "PUT": (arquivos.envio_iniciar, "arquivos"),
    "PUT_BLOCO": (arquivos.envio_bloco, "arquivos"),
    "PUT_FIM": (arquivos.envio_finalizar, "arquivos"),
    "PUT_CANCELAR": (arquivos.envio_cancelar, "arquivos"),
    "MOUSE_MOVE": (entrada.mover_mouse, "entrada"),
    "MOUSE_CLICK": (entrada.clicar, "entrada"),
    "MOUSE_SCROLL": (entrada.rolar, "entrada"),
    "KEY": (entrada.teclar, "entrada"),
    "SCREENSHOT": (tela.capturar_tela, "geral"),
    "TELA_INICIAR": (tela.iniciar_transmissao, "imediato"),
    "TELA_PARAR": (tela.parar_transmissao, "imediato"),
}

# Ações repetitivas: no indicador, entradas consecutivas iguais viram "(×N)".
COLAPSAVEIS = {"MOUSE_MOVE", "MOUSE_SCROLL", "PUT_BLOCO"}


def resumo_para_indicador(acao: str, args: Dict[str, Any]) -> Optional[str]:
    """Texto curto exibido na lista "Atividade" da janela do agente."""
    try:
        if acao == "PING":
            return None
        if acao == "EXEC":
            return f"Executar comando: {str(args.get('cmd', ''))[:80]}"
        if acao == "SYSINFO":
            return "Consultar informações do sistema"
        if acao == "PROCESSOS":
            return "Listar processos"
        if acao == "KILL":
            return f"Encerrar processo PID {args.get('pid')}"
        if acao == "LS":
            return f"Listar pasta: {args.get('caminho') or '(pasta atual)'}"
        if acao == "STAT":
            return f"Ver atributos: {args.get('caminho')}"
        if acao == "GET":
            return f"Download (enviar ao controlador): {args.get('caminho')}"
        if acao == "PUT":
            return f"Upload (receber arquivo): {args.get('nome') or args.get('caminho')}"
        if acao == "PUT_BLOCO":
            return "Recebendo blocos do arquivo"
        if acao == "PUT_FIM":
            return "Upload concluído — verificando SHA-256"
        if acao == "MOUSE_MOVE":
            modo = "absoluto" if args.get("abs", True) else "relativo"
            return f"Mover mouse ({modo}) para {args.get('x')}, {args.get('y')}"
        if acao == "MOUSE_CLICK":
            extra = " duplo" if args.get("duplo") else ""
            return f"Mouse: {args.get('modo', 'clique')}{extra} botão {args.get('botao', 'esq')}"
        if acao == "MOUSE_SCROLL":
            return f"Rolagem do mouse ({args.get('dx', 0)}, {args.get('dy', 0)})"
        if acao == "KEY":
            if "texto" in args:
                return f'Digitar texto: "{str(args["texto"])[:40]}"'
            if "combo" in args:
                combo = args["combo"]
                return "Teclas: " + ("+".join(combo) if isinstance(combo, list) else str(combo))
            return f"Tecla: {args.get('tecla')}"
        if acao == "SCREENSHOT":
            return "Captura de tela (uma imagem)"
        if acao == "TELA_INICIAR":
            return f"INICIAR transmissão contínua da tela ({args.get('fps', 8)} fps)"
        if acao == "TELA_PARAR":
            return "Parar transmissão da tela"
        return acao
    except Exception:
        return acao
