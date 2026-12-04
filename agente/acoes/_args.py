"""Validação dos argumentos recebidos: dado malformado vira erro, nunca travamento."""
from __future__ import annotations

from typing import Any, Dict, Optional

from comum.protocolo import ErroAcao

_OBRIGATORIO = object()


def _ausente(nome: str) -> ErroAcao:
    return ErroAcao("ARGUMENTO_INVALIDO", f"argumento obrigatório ausente: '{nome}'")


def arg_str(args: Dict[str, Any], nome: str, padrao: Any = _OBRIGATORIO,
            max_len: int = 1_000_000) -> Optional[str]:
    valor = args.get(nome, padrao)
    if valor is _OBRIGATORIO:
        raise _ausente(nome)
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser texto")
    if len(valor) > max_len:
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' excede {max_len} caracteres")
    return valor


def arg_int(args: Dict[str, Any], nome: str, padrao: Any = _OBRIGATORIO,
            minimo: Optional[int] = None, maximo: Optional[int] = None,
            ajustar: bool = False) -> int:
    """Inteiro validado. Com ``ajustar=True`` valores fora da faixa são trazidos para o limite."""
    valor = args.get(nome, padrao)
    if valor is _OBRIGATORIO:
        raise _ausente(nome)
    if isinstance(valor, bool):
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser um número inteiro")
    try:
        valor = int(valor)
    except (TypeError, ValueError):
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser um número inteiro") from None
    if minimo is not None and valor < minimo:
        if not ajustar:
            raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser >= {minimo}")
        valor = minimo
    if maximo is not None and valor > maximo:
        if not ajustar:
            raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser <= {maximo}")
        valor = maximo
    return valor


def arg_float(args: Dict[str, Any], nome: str, padrao: Any = _OBRIGATORIO,
              minimo: Optional[float] = None, maximo: Optional[float] = None) -> float:
    valor = args.get(nome, padrao)
    if valor is _OBRIGATORIO:
        raise _ausente(nome)
    try:
        valor = float(valor)
    except (TypeError, ValueError):
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' deve ser um número") from None
    if valor != valor:  # NaN
        raise ErroAcao("ARGUMENTO_INVALIDO", f"'{nome}' inválido")
    if minimo is not None:
        valor = max(minimo, valor)
    if maximo is not None:
        valor = min(maximo, valor)
    return valor


def arg_bool(args: Dict[str, Any], nome: str, padrao: bool = False) -> bool:
    valor = args.get(nome, padrao)
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return bool(valor)
    if isinstance(valor, str):
        return valor.strip().lower() in ("1", "true", "sim", "s", "yes", "y")
    return padrao
