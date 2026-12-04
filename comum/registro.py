"""Logs legíveis (arquivo + console) com data/hora, origem e comando."""
from __future__ import annotations

import datetime as _dt
import json
import logging
import sys
from pathlib import Path
from typing import Any, Optional

RAIZ_PROJETO = Path(__file__).resolve().parent.parent
PASTA_LOGS = RAIZ_PROJETO / "logs"

# Campos com conteúdo binário (base64) não vão inteiros para o log.
_CAMPOS_BINARIOS = {"dados", "imagem"}


def configurar_log(nome: str, pasta: Optional[Path] = None, console: bool = True) -> logging.Logger:
    """Cria logs/<nome>_AAAA-MM-DD.log (UTF-8) e espelha as mensagens no console."""
    pasta = Path(pasta) if pasta else PASTA_LOGS
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / f"{nome}_{_dt.date.today().isoformat()}.log"

    logger = logging.getLogger(nome)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    arq = logging.FileHandler(arquivo, encoding="utf-8")
    arq.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(threadName)-16s | %(message)s"))
    logger.addHandler(arq)

    if console and sys.stdout is not None:
        try:
            sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
        tela = logging.StreamHandler(sys.stdout)
        tela.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%H:%M:%S"))
        logger.addHandler(tela)

    logger.arquivo_log = arquivo  # type: ignore[attr-defined]
    return logger


def resumir(valor: Any, limite: int = 160) -> Any:
    """Versão "enxuta" de args/dados para o log: corta textos longos e base64."""
    if isinstance(valor, dict):
        saida = {}
        for chave, item in valor.items():
            if chave in _CAMPOS_BINARIOS and isinstance(item, str):
                saida[chave] = f"<{len(item)} caracteres base64>"
            else:
                saida[chave] = resumir(item, limite)
        return saida
    if isinstance(valor, list):
        itens = [resumir(v, limite) for v in valor[:10]]
        if len(valor) > 10:
            itens.append(f"... (+{len(valor) - 10} itens)")
        return itens
    if isinstance(valor, str) and len(valor) > limite:
        return valor[:limite] + f"... (+{len(valor) - limite} caracteres)"
    return valor


def formatar_args(args: Any) -> str:
    try:
        return json.dumps(resumir(args), ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(args)[:300]
