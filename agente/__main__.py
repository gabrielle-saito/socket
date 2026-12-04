"""Ponto de entrada do agente:  python -m agente [opções]

O agente é iniciado À MÃO, mostra o indicador visível e só então começa a
escutar. Sem interface gráfica (sem indicador) ele se recusa a rodar.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import sys

from comum import NOME_PROJETO, VERSAO
from comum.protocolo import PORTA_PADRAO
from comum.registro import RAIZ_PROJETO, configurar_log
from comum.seguranca import (SEM_TLS, contexto_servidor, garantir_certificado, gerar_senha,
                             impressao_do_arquivo)
from comum.util import ajustar_dpi, listar_ips, usuario_atual

ATALHO_PADRAO = "<ctrl>+<shift>+<f12>"


def _argumentos() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m agente",
        description=f"{NOME_PROJETO} — AGENTE (máquina controlada). Sempre visível, com consentimento, "
                    "log e kill switch.")
    p.add_argument("--porta", type=int, default=PORTA_PADRAO, help=f"porta TCP de escuta (padrão {PORTA_PADRAO})")
    p.add_argument("--host", default="0.0.0.0", help="interface de escuta (padrão: todas)")
    p.add_argument("--senha", default=None,
                   help="senha fixa (padrão: uma senha aleatória nova a cada execução; "
                        "também pode vir da variável AGENTE_SENHA)")
    p.add_argument("--sem-tls", action="store_true",
                   help="NÃO cifrar o canal (somente para estudar o tráfego no Wireshark)")
    p.add_argument("--sem-confirmacao", action="store_true",
                   help="não pedir confirmação na tela a cada nova conexão")
    p.add_argument("--atalho", default=ATALHO_PADRAO,
                   help=f"atalho global do kill switch no formato pynput (padrão {ATALHO_PADRAO})")
    p.add_argument("--sem-atalho", action="store_true",
                   help="não registrar o atalho global (o botão e o fechar da janela continuam valendo)")
    return p.parse_args()


def main() -> int:
    args = _argumentos()
    ajustar_dpi()  # antes de criar qualquer janela ou capturar a tela
    log = configurar_log("agente")
    log.info("=" * 70)
    log.info("%s v%s — AGENTE iniciado manualmente por '%s' em %s",
             NOME_PROJETO, VERSAO, usuario_atual(), socket.gethostname())

    # Indicador visível é obrigatório: sem interface gráfica, o agente não roda.
    try:
        import tkinter
        from agente.indicador import Indicador
    except Exception as exc:
        log.error("Interface gráfica indisponível (%s). O agente exige o indicador visível e não vai rodar.", exc)
        print("\nERRO: o agente precisa de interface gráfica (tkinter) para mostrar o aviso de controle remoto.\n"
              "Linux: sudo apt install python3-tk   (e rode numa sessão gráfica X11)")
        return 1

    if args.sem_tls:
        contexto, impressao = None, SEM_TLS
        log.warning("TLS DESLIGADO (--sem-tls): o tráfego trafega em texto claro. Use só para estudo.")
    else:
        try:
            cert, chave = garantir_certificado(RAIZ_PROJETO / "certificados")
            contexto, impressao = contexto_servidor(cert, chave), impressao_do_arquivo(cert)
        except Exception as exc:
            log.error("Falha ao preparar o TLS: %s", exc)
            print(f"\nERRO ao preparar o TLS: {exc}")
            return 1
        log.info("Certificado TLS: %s | impressão digital SHA-256: %s", cert, impressao)

    senha = args.senha or os.environ.get("AGENTE_SENHA") or gerar_senha()
    ips = listar_ips()
    atalho_texto = None
    if not args.sem_atalho:
        from agente.atalho import descrever
        atalho_texto = descrever(args.atalho)

    try:
        indicador = Indicador(porta=args.porta, senha=senha, impressao=impressao, ips=ips,
                              atalho=atalho_texto, tls=contexto is not None,
                              consentimento=not args.sem_confirmacao,
                              arquivo_log=str(getattr(log, "arquivo_log", "")))
    except tkinter.TclError as exc:
        log.error("Não foi possível abrir a janela do indicador (%s). O agente não vai rodar.", exc)
        print("\nERRO: não foi possível abrir a janela do indicador (há uma tela/sessão gráfica?).")
        return 1

    from agente.servidor import ServidorAgente
    servidor = ServidorAgente(host=args.host, porta=args.porta, senha=senha, contexto_tls=contexto,
                              impressao=impressao, indicador=indicador, log=log,
                              exigir_consentimento=not args.sem_confirmacao)
    try:
        servidor.iniciar()
    except OSError as exc:
        log.error("Não foi possível escutar na porta %s: %s", args.porta, exc)
        from tkinter import messagebox
        messagebox.showerror("Agente — porta indisponível",
                             f"Não foi possível usar a porta {args.porta}:\n{exc}\n\n"
                             "Talvez outro agente já esteja aberto. Feche-o ou use --porta 5001.")
        return 1

    def encerrar(motivo: str) -> None:
        log.warning("ENCERRANDO o agente: %s", motivo)
        servidor.parar(f"agente encerrado na máquina remota ({motivo})")

    indicador.ao_encerrar = encerrar

    ouvinte = None
    if not args.sem_atalho:
        from agente.atalho import iniciar_atalho
        ouvinte = iniciar_atalho(args.atalho, lambda: indicador.solicitar_encerramento(
            f"atalho {atalho_texto} pressionado"), log)

    def ao_sinal(signum, _frame) -> None:
        indicador.solicitar_encerramento("Ctrl+C / sinal no terminal")

    signal.signal(signal.SIGINT, ao_sinal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, ao_sinal)

    print("\n" + "=" * 64)
    print("  AGENTE DE CONTROLE REMOTO — Trabalho de SO  (janela visível aberta)")
    print(f"  IP(s): {', '.join(ip for ip, _ in ips) or '?'}   Porta: {servidor.porta}")
    print(f"  Senha da sessão: {senha}")
    if atalho_texto:
        print(f"  Para encerrar: botão ENCERRAR, {atalho_texto}, fechar a janela ou Ctrl+C aqui")
    else:
        print("  Para encerrar: botão ENCERRAR, fechar a janela ou Ctrl+C aqui")
    print("=" * 64 + "\n")

    try:
        indicador.executar()
    finally:
        servidor.parar("agente encerrado")
        if ouvinte is not None:
            from agente.atalho import parar_atalho
            parar_atalho(ouvinte)
        log.info("Agente ENCERRADO.")
        logging.shutdown()
    # os._exit garante que nenhuma thread (ex.: um comando demorado) mantenha o processo vivo.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
