"""Testes da interpretação do atalho do kill switch (sem registrar nada no SO)."""
import unittest

from agente.atalho import _interpretar_windows, descrever


class TestAtalho(unittest.TestCase):
    def test_descrever(self):
        self.assertEqual(descrever("<ctrl>+<shift>+<f12>"), "Ctrl+Shift+F12")
        self.assertEqual(descrever("<ctrl>+<alt>+k"), "Ctrl+Alt+K")

    def test_interpretar_para_registerhotkey(self):
        self.assertEqual(_interpretar_windows("<ctrl>+<shift>+<f12>"), (0x0002 | 0x0004, 0x7B))
        self.assertEqual(_interpretar_windows("<ctrl>+<alt>+k"), (0x0002 | 0x0001, ord("K")))
        self.assertIsNone(_interpretar_windows("<f12>"))               # sem modificador: recusado
        self.assertIsNone(_interpretar_windows("<ctrl>+<page_up>"))    # tecla não suportada: usa pynput


if __name__ == "__main__":
    unittest.main()
