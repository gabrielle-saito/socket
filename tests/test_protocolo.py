"""Testes do enquadramento (framing) e do envelope JSON."""
import json
import socket
import struct
import threading
import time
import unittest

from comum import protocolo as p


class TestEnquadramento(unittest.TestCase):
    def setUp(self):
        self.a, self.b = socket.socketpair()
        self.b.settimeout(5)

    def tearDown(self):
        for s in (self.a, self.b):
            try:
                s.close()
            except OSError:
                pass

    def test_ida_e_volta_com_acentos(self):
        msg = p.comando("EXEC", {"cmd": "echo olá, ação — 漢字 ✓"})
        self.a.sendall(p.codificar(msg))
        self.assertEqual(p.receber_mensagem(self.b), msg)

    def test_mensagem_fragmentada_byte_a_byte(self):
        """Um comando partido em vários recv() precisa ser remontado."""
        dados = p.codificar(p.comando("PING", {"x": "y" * 300}))

        def enviar_aos_poucos():
            for i in range(len(dados)):
                self.a.send(dados[i:i + 1])
                if i % 50 == 0:
                    time.sleep(0.001)

        t = threading.Thread(target=enviar_aos_poucos)
        t.start()
        msg = p.receber_mensagem(self.b)
        t.join()
        self.assertEqual(msg["acao"], "PING")
        self.assertEqual(msg["args"]["x"], "y" * 300)

    def test_mensagens_grudadas(self):
        """Dois comandos que chegam num único recv() precisam ser separados."""
        m1, m2, m3 = p.comando("A"), p.comando("B"), p.comando("C")
        self.a.sendall(p.codificar(m1) + p.codificar(m2) + p.codificar(m3))
        self.assertEqual([p.receber_mensagem(self.b)["acao"] for _ in range(3)], ["A", "B", "C"])

    def test_cabecalho_com_tamanho_absurdo(self):
        self.a.sendall(struct.pack("!I", p.TAMANHO_MAXIMO + 1))
        with self.assertRaises(p.ErroProtocolo):
            p.receber_mensagem(self.b)

    def test_json_invalido_nao_quebra_o_fluxo(self):
        ruim = b"{isto nao e json"
        self.a.sendall(struct.pack("!I", len(ruim)) + ruim + p.codificar(p.comando("PING")))
        with self.assertRaises(p.MensagemMalformada):
            p.receber_mensagem(self.b)
        self.assertEqual(p.receber_mensagem(self.b)["acao"], "PING")

    def test_utf8_invalido(self):
        ruim = b"\xff\xfe\xfd"
        self.a.sendall(struct.pack("!I", len(ruim)) + ruim)
        with self.assertRaises(p.MensagemMalformada):
            p.receber_mensagem(self.b)

    def test_envelope_sem_campos_obrigatorios(self):
        for corpo, id_esperado in (({"tipo": "comando", "acao": "X"}, None),
                                   ({"id": "abc", "tipo": "outro", "acao": "X"}, "abc"),
                                   ({"id": "abc", "tipo": "comando"}, "abc"),
                                   ({"id": "abc", "tipo": "comando", "acao": "X", "args": [1]}, "abc"),
                                   ([1, 2, 3], None)):
            dados = json.dumps(corpo).encode()
            self.a.sendall(struct.pack("!I", len(dados)) + dados)
            with self.assertRaises(p.MensagemMalformada) as ctx:
                p.receber_mensagem(self.b)
            self.assertEqual(ctx.exception.id_requisicao, id_esperado)

    def test_conexao_fechada_no_meio_da_mensagem(self):
        self.a.sendall(struct.pack("!I", 100) + b"abc")
        self.a.close()
        with self.assertRaises(p.ConexaoEncerrada):
            p.receber_mensagem(self.b)

    def test_conexao_fechada_limpa(self):
        self.a.close()
        with self.assertRaises(p.ConexaoEncerrada):
            p.receber_mensagem(self.b)

    def test_cabecalho_big_endian(self):
        dados = p.codificar(p.comando("PING"))
        (n,) = struct.unpack("!I", dados[:4])
        self.assertEqual(n, len(dados) - 4)

    def test_mensagem_grande(self):
        msg = p.comando("PUT_BLOCO", {"dados": p.b64(b"\x00\x01" * 400_000)})
        t = threading.Thread(target=lambda: self.a.sendall(p.codificar(msg)))
        t.start()
        recebida = p.receber_mensagem(self.b)
        t.join()
        self.assertEqual(p.de_b64(recebida["args"]["dados"]), b"\x00\x01" * 400_000)


class TestEnvelope(unittest.TestCase):
    def test_respostas(self):
        ok = p.resposta_ok("id1", "LS", {"a": 1})
        self.assertEqual((ok["tipo"], ok["status"], ok["dados"]), ("resposta", "ok", {"a": 1}))
        self.assertNotIn("parcial", ok)
        self.assertTrue(p.resposta_ok("id1", "GET", parcial=True)["parcial"])
        erro = p.resposta_erro("id1", "LS", "NAO_ENCONTRADO", "x")
        self.assertEqual(erro["erro"], {"codigo": "NAO_ENCONTRADO", "mensagem": "x"})

    def test_timestamp_iso_utc(self):
        ts = p.comando("PING")["timestamp"]
        self.assertTrue(ts.endswith("Z") and "T" in ts)

    def test_base64(self):
        self.assertEqual(p.de_b64(p.b64(b"abc\x00")), b"abc\x00")
        with self.assertRaises(p.ErroAcao):
            p.de_b64("@@@ nao e base64")


if __name__ == "__main__":
    unittest.main()
