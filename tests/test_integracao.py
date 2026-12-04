"""Testes de integração: agente real (sem a janela) + controlador real, via TLS em 127.0.0.1.

O indicador gráfico é substituído por um objeto falso SÓ aqui nos testes; o
programa do agente (python -m agente) sempre exige a janela visível.
Mouse e teclado usam uma API falsa: os testes não mexem no seu computador.
"""
import base64
import hashlib
import io
import logging
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from comum import protocolo as p
from comum.seguranca import (SEM_TLS, contexto_cliente, contexto_servidor, garantir_certificado,
                             impressao_do_arquivo)
from agente.acoes import entrada
from agente.servidor import ServidorAgente
from controlador.conexao import ConexaoAgente, ErroAutenticacao, ErroConexao
from controlador.transferencias import baixar_arquivo, enviar_arquivo

SENHA = "teste-senha-123"
LOG = logging.getLogger("testes-agente")
LOG.addHandler(logging.NullHandler())
LOG.propagate = False
LOG_CTRL = logging.getLogger("testes-controlador")
LOG_CTRL.addHandler(logging.NullHandler())
LOG_CTRL.propagate = False


class IndicadorFalso:
    def __init__(self, permitir=True):
        self.permitir = permitir
        self.eventos = []
        self.tela_ativa = False

    def pedir_consentimento(self, origem, nome, timeout):
        self.eventos.append(("consentimento", origem))
        return self.permitir

    def conectado(self, origem, nome):
        self.eventos.append(("conectado", origem))

    def desconectado(self, motivo):
        self.eventos.append(("desconectado", motivo))

    def registrar_comando(self, texto, chave=None):
        self.eventos.append(("comando", texto))

    def registrar_evento(self, texto):
        self.eventos.append(("evento", texto))

    def transmissao_tela(self, ativa):
        self.tela_ativa = ativa


class MouseFalso:
    def __init__(self):
        self.position = (0, 0)
        self.chamadas = []

    def move(self, dx, dy):
        self.position = (self.position[0] + dx, self.position[1] + dy)

    def click(self, botao, n):
        self.chamadas.append(("click", botao, n))

    def press(self, botao):
        self.chamadas.append(("press", botao))

    def release(self, botao):
        self.chamadas.append(("release", botao))

    def scroll(self, dx, dy):
        self.chamadas.append(("scroll", dx, dy))


class TecladoFalso:
    def __init__(self):
        self.chamadas = []

    def type(self, texto):
        self.chamadas.append(("type", texto))

    def press(self, tecla):
        self.chamadas.append(("press", tecla))

    def release(self, tecla):
        self.chamadas.append(("release", tecla))


class _KeyCode:
    @staticmethod
    def from_char(c):
        return f"char:{c}"


def _api_falsa():
    Key = SimpleNamespace(**{n: f"key:{n}" for n in ("ctrl", "shift", "alt", "cmd", "enter", "esc", "tab",
                                                     "space", "f4", "f12", "delete", "up")})
    Button = SimpleNamespace(left="left", right="right", middle="middle")
    return entrada.ApiEntrada(MouseFalso(), TecladoFalso(), Button, Key, _KeyCode)


def _iniciar_servidor(tls=True, permitir=True, pasta=None):
    if tls:
        cert, chave = garantir_certificado(Path(pasta))
        contexto, impressao = contexto_servidor(cert, chave), impressao_do_arquivo(cert)
    else:
        contexto, impressao = None, SEM_TLS
    indicador = IndicadorFalso(permitir)
    servidor = ServidorAgente(host="127.0.0.1", porta=0, senha=SENHA, contexto_tls=contexto, impressao=impressao,
                              indicador=indicador, log=LOG, exigir_consentimento=True)
    servidor.iniciar()
    return servidor, indicador


class TestAgenteControlador(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pasta = Path(cls.tmp.name)
        cls.servidor, cls.indicador = _iniciar_servidor(pasta=cls.pasta / "cert")
        cls.api = _api_falsa()
        entrada.definir_api(cls.api)

    @classmethod
    def tearDownClass(cls):
        cls.servidor.parar("fim dos testes")
        entrada.definir_api(None)
        time.sleep(0.3)
        cls.tmp.cleanup()

    def setUp(self):
        self.conexao = ConexaoAgente("127.0.0.1", self.servidor.porta, SENHA, usar_tls=True, log=LOG_CTRL)
        self.conexao.conectar()

    def tearDown(self):
        self.conexao.fechar()
        for _ in range(50):  # espera o agente liberar a sessão
            if self.servidor.sessao_ativa is None:
                break
            time.sleep(0.05)

    # ------------------------------------------------------------- sessão (RF1)
    def test_handshake_tls_e_info(self):
        self.assertTrue(self.conexao.conectada)
        self.assertTrue(self.conexao.versao_tls.startswith("TLS"))
        self.assertEqual(self.conexao.info_agente["versao_protocolo"], p.VERSAO_PROTOCOLO)
        self.assertEqual(self.conexao.impressao, self.conexao.info_agente["impressao"])
        self.assertIn("pong", self.conexao.requisitar("PING"))
        self.assertTrue(any(e[0] == "consentimento" for e in self.indicador.eventos))

    def test_um_controlador_por_vez(self):
        outra = ConexaoAgente("127.0.0.1", self.servidor.porta, SENHA, log=LOG_CTRL)
        with self.assertRaises(ErroConexao) as ctx:
            outra.conectar()
        self.assertIn("outro controlador", str(ctx.exception))

    def test_acao_desconhecida(self):
        with self.assertRaises(p.ErroAcao) as ctx:
            self.conexao.requisitar("FORMATAR_DISCO")
        self.assertEqual(ctx.exception.codigo, "ACAO_DESCONHECIDA")

    def test_mensagem_malformada_nao_derruba_a_sessao(self):
        ruim = b'{"id": 1, "tipo": "comando"}'
        with self.conexao.canal._lock_envio:
            self.conexao.canal.sock.sendall(struct.pack("!I", len(ruim)) + ruim)
        self.assertIn("pong", self.conexao.requisitar("PING"))

    def test_argumentos_invalidos(self):
        with self.assertRaises(p.ErroAcao) as ctx:
            self.conexao.requisitar("MOUSE_MOVE", {"x": "abc", "y": 1})
        self.assertEqual(ctx.exception.codigo, "ARGUMENTO_INVALIDO")
        with self.assertRaises(p.ErroAcao):
            self.conexao.requisitar("EXEC", {})

    # ------------------------------------------------------------- EXEC (RF2)
    def test_exec_saida_e_codigo(self):
        r = self.conexao.requisitar("EXEC", {"cmd": "echo ola-mundo"})
        self.assertIn("ola-mundo", r["stdout"])
        self.assertEqual(r["codigo"], 0)
        r = self.conexao.requisitar("EXEC", {"cmd": "exit 3"})
        self.assertEqual(r["codigo"], 3)

    def test_exec_stderr(self):
        r = self.conexao.requisitar("EXEC", {"cmd": f'"{sys.executable}" -c "import sys; sys.stderr.write(\'xyz\')"'})
        self.assertIn("xyz", r["stderr"])

    def test_exec_timeout_mata_o_processo(self):
        r = self.conexao.requisitar("EXEC", {"cmd": f'"{sys.executable}" -c "import time; time.sleep(30)"',
                                             "timeout": 1}, timeout=20)
        self.assertTrue(r["expirou"])
        self.assertIsNone(r["codigo"])
        self.assertLess(r["duracao"], 10)

    def test_cd_muda_a_pasta_da_sessao(self):
        alvo = self.pasta / "pasta cd"
        alvo.mkdir(exist_ok=True)
        r = self.conexao.requisitar("EXEC", {"cmd": f'cd "{alvo}"'})
        self.assertEqual(os.path.normcase(r["cwd"]), os.path.normcase(str(alvo)))
        self.conexao.requisitar("EXEC", {"cmd": "echo conteudo> criado.txt"})
        self.assertTrue((alvo / "criado.txt").exists())
        r = self.conexao.requisitar("EXEC", {"cmd": "cd pasta-que-nao-existe"})
        self.assertEqual(r["codigo"], 1)

    # ------------------------------------------------------------- SYSINFO (RF3)
    def test_sysinfo(self):
        r = self.conexao.requisitar("SYSINFO")
        for chave in ("hostname", "usuario", "so", "cpu", "memoria", "discos"):
            self.assertIn(chave, r)
        self.assertGreater(r["memoria"]["total"], 0)
        self.assertEqual(r["agente_pid"], os.getpid())

    # ------------------------------------------------------------- arquivos (RF4, RF5)
    def test_ls_e_stat(self):
        pasta = self.pasta / "ls"
        pasta.mkdir(exist_ok=True)
        (pasta / "b.txt").write_text("conteudo")
        (pasta / "sub").mkdir(exist_ok=True)
        r = self.conexao.requisitar("LS", {"caminho": str(pasta)})
        nomes = [e["nome"] for e in r["entradas"]]
        self.assertEqual(nomes[0], "sub")                    # pastas primeiro
        self.assertIn("b.txt", nomes)
        arquivo = next(e for e in r["entradas"] if e["nome"] == "b.txt")
        self.assertEqual(arquivo["tamanho"], 8)
        st = self.conexao.requisitar("STAT", {"caminho": str(pasta / "b.txt"), "hash": True})
        self.assertEqual(st["sha256"], hashlib.sha256(b"conteudo").hexdigest())
        with self.assertRaises(p.ErroAcao) as ctx:
            self.conexao.requisitar("LS", {"caminho": str(pasta / "nao-existe")})
        self.assertEqual(ctx.exception.codigo, "NAO_ENCONTRADO")

    def test_upload_e_download_com_integridade(self):
        origem = self.pasta / "origem.bin"
        conteudo = os.urandom(1_300_000)  # vários blocos de 256 KiB
        origem.write_bytes(conteudo)
        destino_remoto = self.pasta / "remoto"
        destino_remoto.mkdir(exist_ok=True)
        r = enviar_arquivo(self.conexao, str(origem), str(destino_remoto))
        self.assertEqual(r["tamanho"], len(conteudo))
        self.assertEqual((destino_remoto / "origem.bin").read_bytes(), conteudo)
        self.assertEqual(list(destino_remoto.glob("*.parcial")), [])

        with self.assertRaises(p.ErroAcao) as ctx:   # já existe e sem sobrescrever
            enviar_arquivo(self.conexao, str(origem), str(destino_remoto))
        self.assertEqual(ctx.exception.codigo, "JA_EXISTE")

        local = self.pasta / "baixado.bin"
        r = baixar_arquivo(self.conexao, str(destino_remoto / "origem.bin"), str(local))
        self.assertEqual(local.read_bytes(), conteudo)
        self.assertEqual(r["sha256"], hashlib.sha256(conteudo).hexdigest())

    def test_upload_com_hash_errado_e_descartado(self):
        pasta = self.pasta / "corrompido"
        pasta.mkdir(exist_ok=True)
        tid = self.conexao.requisitar("PUT", {"diretorio": str(pasta), "nome": "x.bin", "tamanho": 3})["transferencia"]
        self.conexao.requisitar("PUT_BLOCO", {"transferencia": tid, "offset": 0, "dados": p.b64(b"abc")})
        with self.assertRaises(p.ErroAcao) as ctx:
            self.conexao.requisitar("PUT_FIM", {"transferencia": tid, "sha256": "0" * 64})
        self.assertEqual(ctx.exception.codigo, "INTEGRIDADE")
        self.assertFalse((pasta / "x.bin").exists())
        self.assertEqual(list(pasta.iterdir()), [])

    def test_bloco_fora_de_ordem(self):
        pasta = self.pasta / "ordem"
        pasta.mkdir(exist_ok=True)
        tid = self.conexao.requisitar("PUT", {"diretorio": str(pasta), "nome": "y.bin", "tamanho": 6})["transferencia"]
        with self.assertRaises(p.ErroAcao) as ctx:
            self.conexao.requisitar("PUT_BLOCO", {"transferencia": tid, "offset": 3, "dados": p.b64(b"def")})
        self.assertEqual(ctx.exception.codigo, "FORA_DE_ORDEM")
        self.conexao.requisitar("PUT_CANCELAR", {"transferencia": tid})

    # ------------------------------------------------------------- entrada (RF6–RF8)
    def test_mouse_mover_absoluto_e_relativo(self):
        r = self.conexao.requisitar("MOUSE_MOVE", {"x": 840, "y": 410, "abs": True})
        self.assertEqual((r["x"], r["y"]), (840, 410))
        r = self.conexao.requisitar("MOUSE_MOVE", {"x": -40, "y": 10, "abs": False})
        self.assertEqual((r["x"], r["y"]), (800, 420))

    def test_mouse_clique_e_rolagem(self):
        self.api.mouse.chamadas.clear()
        self.conexao.requisitar("MOUSE_CLICK", {"botao": "dir", "duplo": False})
        self.conexao.requisitar("MOUSE_CLICK", {"botao": "esq", "duplo": True, "x": 5, "y": 6})
        self.conexao.requisitar("MOUSE_SCROLL", {"dx": 0, "dy": -3})
        self.assertEqual(self.api.mouse.chamadas, [("click", "right", 1), ("click", "left", 2), ("scroll", 0, -3)])
        self.assertEqual(self.api.mouse.position, (5, 6))
        with self.assertRaises(p.ErroAcao):
            self.conexao.requisitar("MOUSE_CLICK", {"botao": "quarto"})

    def test_teclado_texto_e_combinacao(self):
        self.api.teclado.chamadas.clear()
        self.conexao.requisitar("KEY", {"texto": "olá"})
        self.conexao.requisitar("KEY", {"combo": ["ctrl", "c"]})
        self.assertEqual(self.api.teclado.chamadas, [
            ("type", "olá"), ("press", "key:ctrl"), ("press", "char:c"), ("release", "char:c"),
            ("release", "key:ctrl")])
        with self.assertRaises(p.ErroAcao):
            self.conexao.requisitar("KEY", {"combo": ["ctrl", "tecla-inexistente"]})

    def test_ordem_dos_eventos_de_entrada(self):
        """Mouse e teclado chegam em sequência e são executados na mesma ordem."""
        self.api.mouse.chamadas.clear()
        concluidos = threading.Event()
        restantes = [40]

        def ao_responder(_r):
            restantes[0] -= 1
            if restantes[0] == 0:
                concluidos.set()

        for i in range(20):
            self.conexao.requisitar_async("MOUSE_CLICK", {"botao": "esq", "modo": "pressionar"}, ao_responder)
            self.conexao.requisitar_async("MOUSE_CLICK", {"botao": "esq", "modo": "soltar"}, ao_responder)
        self.assertTrue(concluidos.wait(10))
        esperado = [("press", "left"), ("release", "left")] * 20
        self.assertEqual(self.api.mouse.chamadas, esperado)

    # ------------------------------------------------------------- processos (RF11)
    def test_processos_e_kill(self):
        r = self.conexao.requisitar("PROCESSOS")
        self.assertIn(os.getpid(), [proc["pid"] for proc in r["processos"]])
        with self.assertRaises(p.ErroAcao):  # o próprio agente não pode ser morto remotamente
            self.conexao.requisitar("KILL", {"pid": os.getpid()})
        comando_lento = ["ping", "-n", "60", "127.0.0.1"] if sys.platform == "win32" else ["sleep", "60"]
        filho = subprocess.Popen(comando_lento, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            r = self.conexao.requisitar("KILL", {"pid": filho.pid})
            self.assertTrue(r["encerrado"])
            self.assertIsNotNone(filho.wait(timeout=5))
        finally:
            if filho.poll() is None:
                filho.kill()


class TestTela(unittest.TestCase):
    """RF9/RF10 — só roda onde houver tela (pula em servidores sem interface gráfica)."""

    @classmethod
    def setUpClass(cls):
        try:
            import mss
            from agente.acoes.tela import abrir_captura
            with abrir_captura(mss) as sct:
                sct.grab(sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0])
        except Exception as exc:
            raise unittest.SkipTest(f"sem tela disponível: {exc}")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.servidor, cls.indicador = _iniciar_servidor(pasta=Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.servidor.parar("fim")
        time.sleep(0.3)
        cls.tmp.cleanup()

    def test_captura_e_transmissao(self):
        from PIL import Image
        conexao = ConexaoAgente("127.0.0.1", self.servidor.porta, SENHA, log=LOG_CTRL)
        conexao.conectar()
        try:
            r = conexao.requisitar("SCREENSHOT", {"formato": "jpeg", "escala": 0.2, "qualidade": 40})
            img = Image.open(io.BytesIO(base64.b64decode(r["imagem"])))
            self.assertEqual(img.size, (r["largura"], r["altura"]))

            quadros = []
            chegou = threading.Event()

            def ao_quadro(msg):
                quadros.append(msg)
                chegou.set()

            conexao.assinar("FRAME", ao_quadro)
            inicio = conexao.requisitar("TELA_INICIAR", {"fps": 5, "escala": 0.2, "qualidade": 30})
            self.assertTrue(chegou.wait(10), "nenhum quadro recebido")
            self.assertTrue(self.indicador.tela_ativa)
            self.assertEqual(quadros[0]["id"], inicio["fluxo"])
            self.assertTrue(quadros[0]["args"]["completo"])
            conexao.requisitar("TELA_PARAR")
            self.assertFalse(self.indicador.tela_ativa)
        finally:
            conexao.fechar()


class TestSegurancaDaConexao(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_senha_errada_e_recusada(self):
        servidor, indicador = _iniciar_servidor(pasta=Path(self.tmp.name))
        try:
            with self.assertRaises(ErroAutenticacao):
                ConexaoAgente("127.0.0.1", servidor.porta, "senha-errada", log=LOG_CTRL).conectar()
            self.assertFalse(any(e[0] == "conectado" for e in indicador.eventos))
            boa = ConexaoAgente("127.0.0.1", servidor.porta, SENHA, log=LOG_CTRL)  # agente segue funcionando
            boa.conectar()
            boa.fechar()
        finally:
            servidor.parar()

    def test_consentimento_negado(self):
        servidor, _ = _iniciar_servidor(permitir=False, pasta=Path(self.tmp.name))
        try:
            with self.assertRaises(ErroConexao) as ctx:
                ConexaoAgente("127.0.0.1", servidor.porta, SENHA, log=LOG_CTRL).conectar()
            self.assertIn("recusou", str(ctx.exception))
        finally:
            servidor.parar()

    def test_comando_antes_de_autenticar_derruba(self):
        servidor, indicador = _iniciar_servidor(pasta=Path(self.tmp.name))
        try:
            cru = socket.create_connection(("127.0.0.1", servidor.porta), timeout=5)
            sock = contexto_cliente().wrap_socket(cru)
            canal = p.Canal(sock)
            ola = canal.receber()
            self.assertEqual(ola["acao"], "HELLO")
            canal.enviar(p.comando("EXEC", {"cmd": "echo invasao"}))
            resposta = canal.receber()
            self.assertEqual(resposta["erro"]["codigo"], "NAO_AUTENTICADO")
            with self.assertRaises((p.ConexaoEncerrada, OSError)):
                canal.receber()
            canal.fechar()
            self.assertFalse(any(e[0] == "comando" for e in indicador.eventos))
        finally:
            servidor.parar()

    def test_sem_tls_tambem_funciona(self):
        servidor, _ = _iniciar_servidor(tls=False)
        try:
            c = ConexaoAgente("127.0.0.1", servidor.porta, SENHA, usar_tls=False, log=LOG_CTRL)
            c.conectar()
            self.assertEqual(c.impressao, SEM_TLS)
            self.assertIn("pong", c.requisitar("PING"))
            c.fechar()
        finally:
            servidor.parar()

    def test_queda_abrupta_libera_o_agente(self):
        servidor, indicador = _iniciar_servidor(pasta=Path(self.tmp.name))
        try:
            c = ConexaoAgente("127.0.0.1", servidor.porta, SENHA, log=LOG_CTRL)
            c.conectar()
            c.canal.sock.close()  # "puxar o cabo": sem DESCONECTAR
            for _ in range(100):
                if servidor.sessao_ativa is None:
                    break
                time.sleep(0.05)
            self.assertIsNone(servidor.sessao_ativa)
            self.assertTrue(any(e[0] == "desconectado" for e in indicador.eventos))
            nova = ConexaoAgente("127.0.0.1", servidor.porta, SENHA, log=LOG_CTRL)
            nova.conectar()
            nova.fechar()
        finally:
            servidor.parar()

    def test_agente_encerrado_avisa_o_controlador(self):
        servidor, _ = _iniciar_servidor(pasta=Path(self.tmp.name))
        c = ConexaoAgente("127.0.0.1", servidor.porta, SENHA, log=LOG_CTRL)
        motivos = []
        c.ao_desconectar = motivos.append
        c.conectar()
        servidor.parar("kill switch (teste)")
        for _ in range(100):
            if motivos:
                break
            time.sleep(0.05)
        self.assertTrue(motivos and "kill switch" in motivos[0], motivos)


if __name__ == "__main__":
    unittest.main()
