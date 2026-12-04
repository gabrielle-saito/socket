# Roteiro de Teste e Demonstração (até 5 minutos)

**Máquinas:**

- **A — Agente:** o notebook que será controlado.
- **C — Controlador:** o notebook de quem controla.

As duas máquinas pertencem ao grupo e ficam na mesma rede. Se a rede do laboratório isolar os aparelhos,
use o hotspot de um celular do grupo.

## Preparação (antes da apresentação — não conta no tempo)

| # | Onde | Ação | Esperado |
|---|---|---|---|
| P1 | A e C | Rodar `rodar_testes.bat` | Todos os testes `ok` |
| P2 | A e C | Rodar `iniciar_agente.bat` / `iniciar_controlador.bat` uma vez | Dependências instaladas. No Windows, liberar o firewall no agente |
| P3 | C | Criar um arquivo `relatorio_teste.txt` com algum texto | Usado no upload |
| P4 | A | Fechar janelas com dados pessoais | Privacidade (LGPD) |

## Demonstração

| Tempo | # | Onde | Ação | Resultado esperado | Requisito | OK |
|---|---|---|---|---|---|---|
| 0:00 | 1 | A | Dois cliques em `iniciar_agente.bat` | Janela **amarela** no canto: "Agente ATIVO — aguardando conexão", com IP, porta 5000 e senha | Início manual, indicador | ☐ |
| 0:20 | 2 | C | `iniciar_controlador.bat` → "+ Conectar a agente…" → IP, porta e **senha errada** | Erro "Senha incorreta". Na janela de A aparece "Conexão RECUSADA: senha errada" | RF1, segurança | ☐ |
| 0:35 | 3 | C | Conectar de novo com a **senha certa** | Em A aparece "Pedido de controle remoto" | Consentimento | ☐ |
| 0:45 | 4 | A | Clicar **Permitir** | A faixa fica **vermelha piscando**: "Esta máquina está sob controle remoto — Trabalho de SO — Controlador: IP:porta". Em C, o cabeçalho mostra "canal cifrado TLSv1.3" | RF1, indicador, TLS | ☐ |
| 1:00 | 5 | C | Aba **Terminal**: `whoami`, depois `ipconfig` (Linux: `id`, `ip a`) | Saída e "código de saída: 0". Em A, cada comando aparece na lista de atividade | RF2 | ☐ |
| 1:15 | 6 | C | Terminal: `dir arquivo-que-nao-existe` | Mensagem em vermelho (stderr) e código de saída ≠ 0 | RF2 | ☐ |
| 1:25 | 7 | C | Aba **Sistema** → Atualizar | SO, usuário, hostname, CPU, memória e discos de A | RF3 | ☐ |
| 1:40 | 8 | C | Aba **Arquivos**: abrir uma pasta e clicar "Propriedades" num arquivo | Lista com tamanho, data e permissões; atributos (inode, datas) | RF4 | ☐ |
| 1:55 | 9 | C | "Enviar arquivo…" → `relatorio_teste.txt` | "Upload concluído e verificado" com o SHA-256. O arquivo aparece na lista | RF5 | ☐ |
| 2:10 | 10 | C | Selecionar o mesmo arquivo → "Baixar…" | "Download concluído e verificado", com o SHA-256 igual ao do upload | RF5 | ☐ |
| 2:25 | 11 | C | Aba **Mouse e teclado**: X=200, Y=200, absoluto → Mover. Depois "empurrar" → (relativo) | O cursor de A vai para (200,200) e anda 50 px | RF6 | ☐ |
| 2:40 | 12 | C | Botão **Win+R**, digitar `notepad` em "Texto" → Digitar → **Enter** | O Bloco de Notas abre em A | RF7, RF8 | ☐ |
| 2:55 | 13 | C | Digitar "Ola do controlador!" e enviar **ctrl+a** | O texto aparece no Bloco de Notas e é selecionado | RF8 | ☐ |
| 3:10 | 14 | C | Aba **Tela (mini-VNC)** → "Transmitir contínuo", marcar **Controlar** | A tela de A aparece em C. Em A: "Transmissão de tela: ATIVA". **O indicador vermelho aparece na própria imagem** | RF9, RF10 | ☐ |
| 3:25 | 15 | C | Clicar no Bloco de Notas **dentro da imagem** e digitar algo no teclado de C | O cursor e o texto aparecem em A em tempo quase real | RF7, RF8, RF10 | ☐ |
| 3:45 | 16 | C | Aba **Processos** → Atualizar → filtrar "notepad" → selecionar → Encerrar | O processo some da lista e o Bloco de Notas fecha em A | RF11 | ☐ |
| 4:00 | 17 | C | (Opcional, RF12) Conectar a um segundo agente, rodando em C mesmo (127.0.0.1) → "Executar comando em TODOS" → `hostname` | A saída aparece no terminal de cada agente | RF12 | ☐ |
| 4:20 | 18 | A | Pressionar **Ctrl+Shift+F12** (kill switch) | O agente fecha na hora. C mostra "agente foi encerrado na máquina remota" | Kill switch | ☐ |
| 4:35 | 19 | A | Abrir `logs/agente_AAAA-MM-DD.log` | Conexões, falha de senha, consentimento e **cada comando** com data, hora e origem | Log | ☐ |
| 4:50 | 20 | — | Encerramento: resumir que não há persistência, ocultação ou propagação ("apagar a pasta desinstala") | — | Seção 3 | ☐ |

## Testes de robustez (fazer no ensaio; mostrar se sobrar tempo)

| # | Ação | Resultado esperado | OK |
|---|---|---|---|
| R1 | Com C conectado, tentar conectar um segundo controlador | "O agente já está sendo controlado por outro controlador" | ☐ |
| R2 | Em A, clicar **Recusar** no pedido de conexão | C mostra "O usuário da máquina do agente recusou a conexão" | ☐ |
| R3 | Durante a sessão, **desligar o Wi-Fi de C** por alguns segundos | Em até ~90 s A volta ao estado "aguardando" e aceita nova conexão | ☐ |
| R4 | Errar a senha 5 vezes seguidas | Na 6ª tentativa: "Muitas tentativas com senha errada" | ☐ |
| R5 | Terminal: `ping -t 127.0.0.1` (Linux: `ping 127.0.0.1`) com timeout 3 s | "TEMPO ESGOTADO — o processo e seus filhos foram encerrados" | ☐ |
| R6 | Minimizar a janela do agente durante a sessão | Ela volta sozinha (o aviso não pode sumir) | ☐ |
| R7 | Agente com `--sem-tls` + Wireshark (filtro `tcp.port==5000`) | Comandos legíveis em JSON. Com TLS, só aparece *Application Data* cifrado | ☐ |

## Registro do ensaio

| Data | Máquina A (SO / IP) | Máquina C (SO / IP) | Rede | Observações |
|---|---|---|---|---|
| | | | | |
