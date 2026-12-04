"""RF6–RF8 — mouse (mover, clicar, rolar) e teclado (texto e combinações).

Conceito de SO: subsistema de entrada. A injeção é feita pelas APIs PÚBLICAS
do próprio sistema — as mesmas usadas por tecnologia assistiva e automação —,
através da biblioteca pynput:

* Windows: SendInput (user32.dll)
* Linux/X11: extensão XTest
* (macOS: Quartz Event Services)

Este é o ÚNICO módulo do agente dependente do SO para entrada; trocar de
plataforma significa trocar só esta camada.
"""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, List, Set

from comum.protocolo import ErroAcao

from ._args import arg_bool, arg_int, arg_str


class ApiEntrada:
    """Agrupa os objetos da pynput (permite substituir por "falsos" nos testes)."""

    def __init__(self, mouse, teclado, Button, Key, KeyCode):
        self.mouse = mouse
        self.teclado = teclado
        self.Button = Button
        self.Key = Key
        self.KeyCode = KeyCode


_api = None
_lock = threading.Lock()
_botoes_pressionados: Set[Any] = set()
_teclas_pressionadas: Set[Any] = set()

BOTOES = {"esq": "left", "esquerdo": "left", "left": "left",
          "dir": "right", "direito": "right", "right": "right",
          "meio": "middle", "middle": "middle"}

# Nomes aceitos no protocolo -> nome da tecla na pynput (pynput.keyboard.Key)
APELIDOS = {
    "ctrl": "ctrl", "control": "ctrl", "controle": "ctrl",
    "shift": "shift", "alt": "alt", "altgr": "alt_gr", "alt_gr": "alt_gr",
    "win": "cmd", "windows": "cmd", "super": "cmd", "cmd": "cmd", "meta": "cmd",
    "enter": "enter", "return": "enter", "esc": "esc", "escape": "esc", "tab": "tab",
    "espaco": "space", "espaço": "space", "space": "space",
    "backspace": "backspace", "apagar": "backspace", "del": "delete", "delete": "delete",
    "insert": "insert", "ins": "insert", "home": "home", "inicio": "home", "end": "end", "fim": "end",
    "pageup": "page_up", "page_up": "page_up", "pgup": "page_up",
    "pagedown": "page_down", "page_down": "page_down", "pgdn": "page_down",
    "up": "up", "cima": "up", "down": "down", "baixo": "down",
    "left": "left", "esquerda": "left", "right": "right", "direita": "right",
    "capslock": "caps_lock", "caps_lock": "caps_lock", "printscreen": "print_screen",
    "print_screen": "print_screen", "menu": "menu", "pause": "pause",
    "numlock": "num_lock", "num_lock": "num_lock", "scrolllock": "scroll_lock",
}


def _carregar() -> ApiEntrada:
    global _api
    with _lock:
        if _api is None:
            try:
                from pynput import keyboard, mouse
                _api = ApiEntrada(mouse.Controller(), keyboard.Controller(),
                                  mouse.Button, keyboard.Key, keyboard.KeyCode)
            except Exception as exc:
                raise ErroAcao("ENTRADA_INDISPONIVEL",
                               f"API de entrada do SO indisponível ({exc}). "
                               "No Linux é preciso uma sessão X11 (não Wayland).") from None
        return _api


def definir_api(api) -> None:
    """Usado pelos testes automatizados para injetar uma API falsa."""
    global _api
    with _lock:
        _api = api
        _botoes_pressionados.clear()
        _teclas_pressionadas.clear()


def _posicao(api) -> Dict[str, int]:
    x, y = api.mouse.position
    return {"x": int(x), "y": int(y)}


def mover_mouse(req) -> Dict[str, Any]:
    api = _carregar()
    x = arg_int(req.args, "x", minimo=-100_000, maximo=100_000)
    y = arg_int(req.args, "y", minimo=-100_000, maximo=100_000)
    if arg_bool(req.args, "abs", True):
        api.mouse.position = (x, y)
    else:
        api.mouse.move(x, y)
    return _posicao(api)


def clicar(req) -> Dict[str, Any]:
    api = _carregar()
    nome = str(req.args.get("botao", "esq")).lower()
    if nome not in BOTOES:
        raise ErroAcao("ARGUMENTO_INVALIDO", f"botão inválido: {nome} (use esq, dir ou meio)")
    botao = getattr(api.Button, BOTOES[nome])
    if "x" in req.args and "y" in req.args:
        api.mouse.position = (arg_int(req.args, "x", minimo=-100_000, maximo=100_000),
                              arg_int(req.args, "y", minimo=-100_000, maximo=100_000))
    modo = str(req.args.get("modo", "clique")).lower()
    duplo = arg_bool(req.args, "duplo", False)
    if modo == "clique":
        api.mouse.click(botao, 2 if duplo else 1)
    elif modo == "pressionar":
        api.mouse.press(botao)
        _botoes_pressionados.add(botao)
    elif modo == "soltar":
        api.mouse.release(botao)
        _botoes_pressionados.discard(botao)
    else:
        raise ErroAcao("ARGUMENTO_INVALIDO", "modo deve ser clique, pressionar ou soltar")
    return {**_posicao(api), "botao": nome, "modo": modo, "duplo": duplo}


def rolar(req) -> Dict[str, Any]:
    api = _carregar()
    dx = arg_int(req.args, "dx", 0, minimo=-50, maximo=50, ajustar=True)
    dy = arg_int(req.args, "dy", 0, minimo=-50, maximo=50, ajustar=True)
    api.mouse.scroll(dx, dy)
    return {"dx": dx, "dy": dy}


def resolver_tecla(api, nome: Any):
    if not isinstance(nome, str) or not nome:
        raise ErroAcao("ARGUMENTO_INVALIDO", f"tecla inválida: {nome!r}")
    if len(nome) == 1:
        return api.KeyCode.from_char(nome.lower() if nome.isalpha() else nome)
    chave = nome.strip().lower().replace(" ", "").replace("-", "_")
    chave = APELIDOS.get(chave, chave)
    if not re.fullmatch(r"[a-z_0-9]+", chave):
        raise ErroAcao("ARGUMENTO_INVALIDO", f"tecla desconhecida: {nome}")
    tecla = getattr(api.Key, chave, None)
    if tecla is None:
        raise ErroAcao("ARGUMENTO_INVALIDO", f"tecla desconhecida: {nome}")
    return tecla


def _como_lista(combo: Any) -> List[str]:
    if isinstance(combo, str):
        partes = [p.strip() for p in combo.split("+")]
        if combo.endswith("++"):          # ex.: "ctrl++" -> ctrl e "+"
            partes = [p for p in partes if p] + ["+"]
        return [p for p in partes if p]
    if isinstance(combo, list) and all(isinstance(p, str) for p in combo):
        return combo
    raise ErroAcao("ARGUMENTO_INVALIDO", "'combo' deve ser uma lista de teclas ou texto 'ctrl+c'")


def teclar(req) -> Dict[str, Any]:
    api = _carregar()
    args = req.args
    try:
        if "texto" in args:
            texto = arg_str(args, "texto", max_len=10_000)
            api.teclado.type(texto)
            return {"digitados": len(texto)}
        if "combo" in args:
            nomes = _como_lista(args["combo"])
            if not 1 <= len(nomes) <= 6:
                raise ErroAcao("ARGUMENTO_INVALIDO", "combinação deve ter de 1 a 6 teclas")
            teclas = [resolver_tecla(api, n) for n in nomes]  # valida tudo antes de pressionar
            pressionadas = []
            try:
                for tecla in teclas:
                    api.teclado.press(tecla)
                    pressionadas.append(tecla)
            finally:
                for tecla in reversed(pressionadas):  # sempre solta, mesmo se der erro
                    api.teclado.release(tecla)
            return {"combo": nomes}
        if "tecla" in args:
            tecla = resolver_tecla(api, args["tecla"])
            modo = str(args.get("modo", "toque")).lower()
            if modo in ("toque", "pressionar"):
                api.teclado.press(tecla)
                _teclas_pressionadas.add(tecla)
            if modo in ("toque", "soltar"):
                api.teclado.release(tecla)
                _teclas_pressionadas.discard(tecla)
            if modo not in ("toque", "pressionar", "soltar"):
                raise ErroAcao("ARGUMENTO_INVALIDO", "modo deve ser toque, pressionar ou soltar")
            return {"tecla": args["tecla"], "modo": modo}
    except ErroAcao:
        raise
    except Exception as exc:
        raise ErroAcao("ENTRADA_FALHOU", f"falha ao injetar teclado: {exc}") from None
    raise ErroAcao("ARGUMENTO_INVALIDO", "informe 'texto', 'combo' ou 'tecla'")


def liberar_tudo() -> None:
    """Solta botões/teclas que ficaram pressionados (ex.: sessão caiu no meio de um arraste)."""
    api = _api
    if api is None:
        return
    for botao in list(_botoes_pressionados):
        try:
            api.mouse.release(botao)
        except Exception:
            pass
    for tecla in list(_teclas_pressionadas):
        try:
            api.teclado.release(tecla)
        except Exception:
            pass
    _botoes_pressionados.clear()
    _teclas_pressionadas.clear()
