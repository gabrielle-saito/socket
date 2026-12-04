"""RF9 (captura de tela sob demanda) e RF10 (tela contínua — "mini-VNC").

Conceito de SO: subsistema de saída/vídeo. A biblioteca mss lê o framebuffer
pela API do SO (GDI BitBlt no Windows, XGetImage/XShm no Linux/X11).

Tela contínua com "dirty rectangles": a cada quadro o agente compara a imagem
atual com a anterior (ImageChops.difference) e envia SÓ o retângulo que mudou,
comprimido em JPEG. Se nada mudou, nada é enviado. A cada 5 s vai um quadro
completo para corrigir qualquer divergência.
"""
from __future__ import annotations

import io
import threading
import time
from typing import Any, Dict

from comum.protocolo import ErroAcao, b64, evento

from ._args import arg_float, arg_int

INTERVALO_QUADRO_COMPLETO = 5.0


def _importar():
    try:
        import mss
        from PIL import Image, ImageChops
        return mss, Image, ImageChops
    except Exception as exc:
        raise ErroAcao("TELA_INDISPONIVEL", f"captura de tela indisponível: {exc}") from None


def abrir_captura(mss):
    """Abre o capturador de tela: mss 10+ usa mss.MSS; versões anteriores, mss.mss."""
    return (getattr(mss, "MSS", None) or mss.mss)()


def _escolher_monitor(sct, indice: int):
    monitores = sct.monitors  # [0] = todos os monitores juntos; [1..n] = cada monitor
    if not 0 <= indice < len(monitores):
        indice = 1 if len(monitores) > 1 else 0
    m = monitores[indice]
    return indice, {"indice": indice, "left": m["left"], "top": m["top"],
                    "largura": m["width"], "altura": m["height"]}, m


def _capturar(sct, Image, monitor):
    try:
        shot = sct.grab(monitor)
    except Exception as exc:  # ex.: tela bloqueada / área de trabalho segura (UAC)
        raise ErroAcao("TELA_INDISPONIVEL", f"falha ao capturar a tela: {exc}") from None
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def _reduzir(Image, img, escala: float):
    if escala >= 0.999:
        return img
    tamanho = (max(1, round(img.width * escala)), max(1, round(img.height * escala)))
    return img.resize(tamanho, Image.BILINEAR)


def _codificar(img, formato: str, qualidade: int) -> bytes:
    buf = io.BytesIO()
    if formato == "png":
        img.save(buf, "PNG", compress_level=6)
    else:
        img.save(buf, "JPEG", quality=qualidade)
    return buf.getvalue()


def capturar_tela(req) -> Dict[str, Any]:
    mss, Image, _ = _importar()
    formato = str(req.args.get("formato", "png")).lower()
    formato = "jpeg" if formato in ("jpg", "jpeg") else formato
    if formato not in ("png", "jpeg"):
        raise ErroAcao("ARGUMENTO_INVALIDO", "formato deve ser png ou jpeg")
    qualidade = arg_int(req.args, "qualidade", 70, minimo=10, maximo=95, ajustar=True)
    escala = arg_float(req.args, "escala", 1.0, minimo=0.1, maximo=1.0)
    indice = arg_int(req.args, "monitor", 1, minimo=0, maximo=32, ajustar=True)
    with abrir_captura(mss) as sct:
        _, info_monitor, monitor = _escolher_monitor(sct, indice)
        img = _capturar(sct, Image, monitor)
        n_monitores = len(sct.monitors) - 1
    img = _reduzir(Image, img, escala)
    dados = _codificar(img, formato, qualidade)
    return {"formato": formato, "imagem": b64(dados), "largura": img.width, "altura": img.height,
            "bytes": len(dados), "monitor": info_monitor, "monitores": n_monitores}


class TransmissorTela(threading.Thread):
    """Thread que captura e envia quadros (eventos FRAME) até ser parada."""

    def __init__(self, sessao, id_fluxo: str, fps: int, qualidade: int, escala: float, monitor: int):
        super().__init__(name="transmissor-tela", daemon=True)
        self.sessao = sessao
        self.id_fluxo = id_fluxo
        self.fps = fps
        self.qualidade = qualidade
        self.escala = escala
        self.monitor = monitor
        self._parar = threading.Event()

    def parar(self) -> None:
        self._parar.set()

    def _enviar_evento(self, acao: str, args: Dict[str, Any]) -> None:
        self.sessao.enviar(evento(acao, args, id_=self.id_fluxo))

    def run(self) -> None:
        intervalo = 1.0 / self.fps
        try:
            mss, Image, ImageChops = _importar()
            with abrir_captura(mss) as sct:
                _, info_monitor, monitor = _escolher_monitor(sct, self.monitor)
                anterior = None
                ultimo_completo = 0.0
                seq = 0
                while not self._parar.is_set() and self.sessao.ativa:
                    t0 = time.monotonic()
                    img = _reduzir(Image, _capturar(sct, Image, monitor), self.escala)
                    completo = (anterior is None or anterior.size != img.size
                                or t0 - ultimo_completo >= INTERVALO_QUADRO_COMPLETO)
                    regiao = None
                    if completo:
                        regiao = (0, 0, img.width, img.height)
                    else:
                        caixa = ImageChops.difference(img, anterior).getbbox()
                        if caixa:
                            esq, topo, dir_, base = caixa
                            caixa = (max(0, esq - 2), max(0, topo - 2),
                                     min(img.width, dir_ + 2), min(img.height, base + 2))
                            area = (caixa[2] - caixa[0]) * (caixa[3] - caixa[1])
                            if area > 0.6 * img.width * img.height:
                                completo, regiao = True, (0, 0, img.width, img.height)
                            else:
                                regiao = caixa
                    if regiao:
                        recorte = img if completo else img.crop(regiao)
                        dados = _codificar(recorte, "jpeg", self.qualidade)
                        self._enviar_evento("FRAME", {
                            "seq": seq, "completo": completo,
                            "x": regiao[0], "y": regiao[1],
                            "largura": recorte.width, "altura": recorte.height,
                            "total_largura": img.width, "total_altura": img.height,
                            "monitor": info_monitor, "formato": "jpeg", "imagem": b64(dados),
                        })
                        seq += 1
                        if completo:
                            ultimo_completo = t0
                    anterior = img
                    espera = intervalo - (time.monotonic() - t0)
                    if espera > 0:
                        self._parar.wait(espera)
        except Exception as exc:
            if self.sessao.ativa and not self._parar.is_set():
                mensagem = exc.mensagem if isinstance(exc, ErroAcao) else str(exc)
                try:
                    self._enviar_evento("TELA_ERRO", {"mensagem": mensagem})
                except Exception:
                    pass
        finally:
            with self.sessao.lock:
                atual = self.sessao.transmissor is self
                if atual:
                    self.sessao.transmissor = None
            if atual:
                self.sessao.indicador.transmissao_tela(False)


def iniciar_transmissao(req) -> Dict[str, Any]:
    _importar()  # falha cedo se mss/Pillow não estiverem disponíveis
    fps = arg_int(req.args, "fps", 8, minimo=1, maximo=30, ajustar=True)
    qualidade = arg_int(req.args, "qualidade", 55, minimo=10, maximo=95, ajustar=True)
    escala = arg_float(req.args, "escala", 0.75, minimo=0.1, maximo=1.0)
    monitor = arg_int(req.args, "monitor", 1, minimo=0, maximo=32, ajustar=True)
    sessao = req.sessao
    novo = TransmissorTela(sessao, req.id, fps, qualidade, escala, monitor)
    with sessao.lock:
        antigo = sessao.transmissor
        sessao.transmissor = novo
    if antigo:
        antigo.parar()
    sessao.indicador.transmissao_tela(True)  # o aviso aparece ANTES do primeiro quadro sair
    novo.start()
    return {"fluxo": req.id, "fps": fps, "qualidade": qualidade, "escala": escala, "monitor": monitor}


def parar_transmissao(req) -> Dict[str, Any]:
    sessao = req.sessao
    with sessao.lock:
        atual = sessao.transmissor
        sessao.transmissor = None
    if atual:
        atual.parar()
    sessao.indicador.transmissao_tela(False)
    return {"parado": atual is not None}
