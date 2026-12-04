"""Interface gráfica (Tkinter) do controlador.

Regra de ouro de concorrência: só a thread principal mexe nos widgets. As
threads de rede entregam resultados por ``Aplicacao.na_gui(funcao, *args)``,
que enfileira a chamada para a thread da interface (produtor/consumidor).
"""
