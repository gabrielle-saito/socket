"""Testes da autenticação (HMAC desafio-resposta) e do certificado TLS."""
import re
import tempfile
import unittest
from pathlib import Path

from comum import seguranca as s


class TestProvas(unittest.TestCase):
    def setUp(self):
        self.a, self.c = s.novo_desafio(), s.novo_desafio()
        self.fp = "AA:BB:CC"

    def test_mesma_entrada_mesma_prova(self):
        p1 = s.calcular_prova("senha", "controlador", self.a, self.c, self.fp)
        p2 = s.calcular_prova("senha", "controlador", self.a, self.c, self.fp)
        self.assertTrue(s.provas_iguais(p1, p2))

    def test_senha_errada_muda_a_prova(self):
        self.assertFalse(s.provas_iguais(s.calcular_prova("senha", "controlador", self.a, self.c, self.fp),
                                         s.calcular_prova("Senha", "controlador", self.a, self.c, self.fp)))

    def test_papel_impede_reflexao(self):
        """A prova do controlador não serve como prova do agente (e vice-versa)."""
        self.assertNotEqual(s.calcular_prova("x", "controlador", self.a, self.c, self.fp),
                            s.calcular_prova("x", "agente", self.a, self.c, self.fp))

    def test_vinculo_com_certificado(self):
        """Certificado diferente (MITM) => prova diferente."""
        self.assertNotEqual(s.calcular_prova("x", "controlador", self.a, self.c, "AA:BB:CC"),
                            s.calcular_prova("x", "controlador", self.a, self.c, "AA:BB:CD"))

    def test_desafios_aleatorios(self):
        self.assertNotEqual(s.novo_desafio(), s.novo_desafio())
        self.assertEqual(len(s.novo_desafio()), 64)

    def test_formato_senha(self):
        senha = s.gerar_senha()
        self.assertRegex(senha, r"^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$")
        self.assertNotEqual(senha, s.gerar_senha())


class TestCertificado(unittest.TestCase):
    def test_gera_uma_vez_e_carrega(self):
        with tempfile.TemporaryDirectory() as pasta:
            cert, chave = s.garantir_certificado(Path(pasta))
            self.assertTrue(cert.exists() and chave.exists())
            fp = s.impressao_do_arquivo(cert)
            self.assertTrue(re.fullmatch(r"([0-9A-F]{2}:){31}[0-9A-F]{2}", fp))
            conteudo = cert.read_bytes()
            s.garantir_certificado(Path(pasta))           # não regera
            self.assertEqual(cert.read_bytes(), conteudo)
            s.contexto_servidor(cert, chave)             # carrega sem erro


if __name__ == "__main__":
    unittest.main()
