# Administração Remota Didática — Trabalho Final de SO

Ferramenta cliente-servidor sobre **sockets TCP + TLS** que envia comandos a uma máquina remota e
controla mouse, teclado e tela, no espírito de um VNC didático.

Toda a operação é **visível e consentida**:

- o agente só roda iniciado à mão;
- enquanto houver controle, ele mostra o aviso *"Esta máquina está sob controle remoto — Trabalho de SO"*
  com o endereço do controlador;
- ele pede permissão a cada conexão;
- ele registra tudo em log;
- ele pode ser encerrado a qualquer momento na própria máquina (kill switch).

| Programa | Papel | Roda na máquina… |
|---|---|---|
| **Agente** (`iniciar_agente`) | servidor TCP ("slave") | que **será controlada** |
| **Controlador** (`iniciar_controlador`) | cliente TCP ("master"), com interface gráfica | de **quem controla** |

---

## 1. Antes de começar (nas DUAS máquinas)

1. **Python 3.9 ou mais novo.**
   - **Windows:** baixe em <https://www.python.org/downloads/> e, na primeira tela do instalador,
     **marque "Add python.exe to PATH"**. Também dá para instalar pelo PowerShell:
     `winget install -e --id Python.Python.3.12`
   - **Linux (Ubuntu/Debian):** `sudo apt install python3 python3-venv python3-tk python3-dev build-essential`
2. **Internet na primeira execução.** Os scripts baixam as bibliotecas sozinhos, uma única vez.
3. **As duas máquinas na mesma rede** (mesmo Wi-Fi ou cabo).
   Redes de universidade e de visitantes costumam isolar os aparelhos entre si.
   Se a conexão não sair, use o **roteador do celular** (hotspot) com as duas máquinas conectadas nele.

Copie a pasta inteira do projeto para as duas máquinas (por git, pendrive ou zip).

## 2. Passo a passo (Windows)

### Na máquina que SERÁ CONTROLADA (agente)

1. Dê dois cliques em **`iniciar_agente.bat`**.
   Na primeira vez ele instala tudo sozinho (cerca de 1 minuto) e depois abre o agente.
2. Se o **Firewall do Windows** perguntar, clique em **"Permitir acesso"**.
   Marque também "Redes públicas" se a rede estiver como pública.
3. Uma janela aparece no canto da tela com o **IP**, a **porta** (5000) e a **senha da sessão**.
   Passe esses dados para quem vai controlar.

### Na máquina que VAI CONTROLAR (controlador)

1. Dê dois cliques em **`iniciar_controlador.bat`**.
2. Clique em **"+ Conectar a agente…"** e digite o **IP**, a **porta** e a **senha** que aparecem na janela do agente.
3. Na máquina do agente aparece **"Pedido de controle remoto"**. Lá, clique em **Permitir**.
4. Pronto! Use as abas:

| Aba | Requisito | O que faz |
|---|---|---|
| Terminal (EXEC) | RF2 | Roda comandos (`dir`, `ipconfig`, `tasklist`, `cd pasta`…) e mostra a saída e o código de saída |
| Sistema | RF3 | Mostra SO, usuário, hostname, CPU, memória e discos |
| Arquivos | RF4, RF5 | Navega nas pastas, mostra atributos, **baixa** e **envia** arquivos com verificação SHA-256 |
| Mouse e teclado | RF6–RF8 | Move o cursor (absoluto e relativo), clica, rola, digita texto e envia combinações (`ctrl+c`, `win+r`…) |
| Tela (mini-VNC) | RF9, RF10 | Captura a tela ou **transmite continuamente**. Com "Controlar" marcado, clicar e digitar na imagem controla a máquina |
| Processos | RF11 | Lista processos e encerra um processo por PID |

Dá para conectar em **vários agentes ao mesmo tempo** (RF12): eles aparecem na lista da esquerda, e o botão
"Executar comando em TODOS" manda o mesmo comando para todos.

### Como encerrar o agente (kill switch)

Qualquer uma destas formas, sempre **na máquina do agente**:

- botão vermelho **ENCERRAR AGORA**;
- atalho **Ctrl+Shift+F12**, que funciona mesmo com outra janela em foco;
- **fechar a janela** do agente;
- **Ctrl+C** no terminal preto do agente.

O controlador recebe o aviso "agente encerrado na máquina remota".

## 3. Linux

```bash
chmod +x *.sh
./iniciar_agente.sh        # na máquina controlada
./iniciar_controlador.sh   # na máquina que controla
```

Mouse, teclado e captura de tela precisam de sessão **X11**: na tela de login, escolha "Ubuntu on Xorg".
Em sessões Wayland o agente funciona para comandos e arquivos, mas mouse, teclado e tela ficam indisponíveis.

## 4. Teste rápido numa máquina só

1. Abra `iniciar_agente.bat`.
2. Abra `iniciar_controlador.bat` e conecte em **127.0.0.1**, porta 5000, com a senha mostrada.

Cuidado: na aba Tela, controlar a própria máquina cria um "espelho infinito", e isso é esperado.

## 5. Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| "Python 3.9 ou mais novo não foi encontrado" | Python ausente ou fora do PATH | Instale marcando "Add python.exe to PATH" e abra o `.bat` de novo |
| "Tempo esgotado ao conectar" | Firewall bloqueando, IP errado ou rede com isolamento | Libere o Python no firewall do **agente**, confira o IP ou use o hotspot do celular |
| "Conexão recusada" | Agente fechado ou porta diferente | Abra o agente e confira a porta mostrada na janela dele |
| "Senha incorreta" | Senha digitada errada | Cada execução do agente gera uma senha nova. Use a que está na janela |
| "O agente já está sendo controlado" | Outro controlador já está conectado | Cada agente atende um controlador por vez. Desconecte o outro |
| Mouse vai para o lugar errado | Mais de um monitor | Escolha o monitor certo na aba Tela (1, 2…) |
| `pip` falha no Linux | Falta compilador para o `evdev` | `sudo apt install python3-dev build-essential` |

Para conferir se a porta está acessível, rode no PowerShell da máquina controladora:
`Test-NetConnection <IP-do-agente> -Port 5000`.

Se o firewall não perguntar nada e a conexão não sair, crie a regra manualmente. No PowerShell **como
administrador**, na máquina do agente:

```powershell
New-NetFirewallRule -DisplayName "Trabalho SO - Agente" -Direction Inbound -Protocol TCP -LocalPort 5000 -Action Allow
# depois da apresentação, remova:
Remove-NetFirewallRule -DisplayName "Trabalho SO - Agente"
```

## 6. Opções do agente (linha de comando)

```
iniciar_agente.bat --porta 5001          # outra porta
iniciar_agente.bat --senha minhasenha    # senha fixa em vez de aleatória
iniciar_agente.bat --sem-confirmacao     # não perguntar "Permitir?" a cada conexão
iniciar_agente.bat --sem-tls             # SEM cifragem: só para mostrar o tráfego no Wireshark
```

Se usar `--sem-tls` no agente, desmarque "Cifrar o canal com TLS" ao conectar no controlador.

## 7. Testes automatizados

`rodar_testes.bat` (Windows) ou `./rodar_testes.sh` (Linux) executam 49 testes.
Os testes cobrem:

- framing, com mensagens fragmentadas, grudadas e malformadas;
- HMAC e certificado;
- sessão real sobre TLS em 127.0.0.1: EXEC, SYSINFO, LS, upload e download com SHA-256, mouse e teclado,
  processos, captura e transmissão de tela;
- senha errada, consentimento negado, controlador ocupado e queda abrupta.

Mouse e teclado usam uma API falsa, então os testes **não** mexem no seu computador.

## 8. Estrutura do projeto

```
comum/            biblioteca compartilhada (os dois lados usam o mesmo protocolo)
  protocolo.py      framing [4 bytes de tamanho][JSON UTF-8], envelope, exceções
  seguranca.py      TLS, certificado autoassinado, autenticação HMAC desafio-resposta
  registro.py       logs em arquivo (data/hora, origem, comando)
  util.py           filas de trabalho (threads), rede, DPI
agente/           programa da máquina controlada
  __main__.py       inicialização manual, indicador obrigatório, kill switch
  servidor.py       socket de escuta, TLS, handshake, consentimento, um controlador por vez
  sessao.py         laço de recepção, despacho para threads, vigia de inatividade
  indicador.py      janela visível (aviso, atividade, consentimento, botão ENCERRAR)
  atalho.py         atalho global do kill switch
  acoes/            uma função por ação do protocolo (EXEC, LS, GET, PUT, MOUSE_*, KEY, SCREENSHOT…)
controlador/      programa do operador
  conexao.py        cliente: handshake, correlação assíncrona por id, keepalive
  transferencias.py download e upload em blocos com SHA-256
  gui/              interface Tkinter (lista de agentes + abas)
tests/            testes automatizados
docs/             PROTOCOLO.md, RELATORIO.md, ROTEIRO_DE_TESTE.md
logs/             (gerado) agente_AAAA-MM-DD.log e controlador_AAAA-MM-DD.log
certificados/     (gerado) certificado TLS do agente; NÃO compartilhe a chave privada
```

## 9. Documentação

- [docs/PROTOCOLO.md](docs/PROTOCOLO.md): especificação do protocolo (framing, envelope, handshake, ações e erros)
- [docs/RELATORIO.md](docs/RELATORIO.md): relatório técnico (arquitetura, decisões, conceitos de SO, análise ética e legal)
- [docs/ROTEIRO_DE_TESTE.md](docs/ROTEIRO_DE_TESTE.md): roteiro da demonstração de 5 minutos

## 10. Regras de uso (Seção 3 do enunciado)

- Use **somente** em máquinas do grupo ou do laboratório, com o dono presente e de acordo.
- O agente **nunca** se esconde. Ele não instala nada, não inicia sozinho, não se copia, não se disfarça e
  não grava teclas do usuário local.
- Para "desinstalar", basta apagar a pasta. Nada fica no registro do Windows nem na inicialização do sistema.
