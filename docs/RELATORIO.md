# Relatório Técnico — Ferramenta de Administração Remota via Sockets

**Disciplina:** Sistemas Operacionais — Trabalho Final
**Integrantes:** _GABRIELLE MIYUKI SAITO_ · _MANUELLY MAY BRITES_ · _STEFANI PERIN WILSEM_
**Data:** _06/12/2026_

---

## 1. Introdução

Este trabalho implementa uma ferramenta de administração remota (RAT — *Remote Administration Tool*) no modelo
cliente-servidor sobre sockets TCP/IP. Um **controlador** (console do operador) conecta-se a um ou mais
**agentes** (máquinas administradas). Por cada conexão, ele pode:

- executar comandos de shell;
- consultar informações do sistema;
- navegar e transferir arquivos;
- mover o mouse, clicar e digitar;
- ver a tela, por captura única ou transmissão contínua;
- listar e encerrar processos.

A funcionalidade técnica é a mesma de produtos como VNC, RDP e TeamViewer, e também a de malwares históricos
como o Back Orifice (1998). O que separa as duas famílias não é o código de rede nem a injeção de entrada, mas
três escolhas de projeto: **consentimento**, **transparência** e **ausência de ocultação**. Por isso, o
projeto trata essas escolhas como requisitos de primeira classe, implementados no código e verificados por
testes automatizados. Não são uma observação no fim do relatório.

Escolhemos **Python 3**, como recomendado no enunciado, por três razões:

- bibliotecas prontas para as APIs de entrada e de tela do SO (`pynput`, `mss`);
- módulos `socket` e `ssl` diretos;
- código legível para estudo.

Toda a lógica de rede, protocolo, framing, concorrência e segurança foi escrita pelo grupo sobre os sockets
crus, sem frameworks de RPC.

## 2. Arquitetura

### 2.1 Visão geral

```
┌──────────────────────────┐        TCP + TLS 1.3         ┌──────────────────────────────────┐
│ CONTROLADOR (cliente)    │  ───── comandos ──────────▶  │ AGENTE (servidor, porta 5000)    │
│ Tkinter: lista de agentes│                              │ Indicador visível (Tkinter)      │
│ + abas por capacidade    │  ◀──── respostas/eventos ──  │ Log em arquivo · Kill switch     │
└──────────────────────────┘                              └───────────────┬──────────────────┘
                                                                          │
                          ┌───────────────┬───────────────┬───────────────┼───────────────┐
                          ▼               ▼               ▼               ▼               ▼
                     Processos       Arquivos         Entrada           Tela          Sistema
                   (subprocess,    (scandir, stat,   (SendInput /    (GDI BitBlt /   (psutil:
                    pipes, kill)    fsync, replace)    XTest)          XGetImage)    /proc, WMI)
```

O código está dividido em três pacotes:

- **`comum/`** é a biblioteca compartilhada: protocolo, segurança, log e utilidades. Os dois programas usam
  *exatamente* o mesmo código de framing e autenticação, como pede o enunciado ("os dois lados usam a mesma
  biblioteca de protocolo").
- **`agente/`** contém o servidor e as ações. Cada ação do protocolo é uma função em `agente/acoes/`,
  registrada numa tabela `ação → (função, faixa de execução)`. Acrescentar uma capacidade significa escrever
  uma função e adicionar uma linha na tabela.
- **`controlador/`** contém o cliente (`conexao.py`), as transferências e a interface gráfica (`gui/`), com
  um painel e seis abas por agente.

### 2.2 Fluxo de uma sessão

1. O operador da máquina administrada **inicia o agente à mão** (`iniciar_agente.bat`). A janela do indicador
   aparece *antes* de o socket começar a escutar. Ela mostra IP, porta e uma **senha aleatória** gerada para
   aquela execução.
2. O controlador abre a conexão TCP e faz o handshake TLS.
3. O agente envia `HELLO` com um desafio aleatório. O controlador responde `AUTH` com a prova HMAC e seu
   próprio desafio (Seção 5).
4. Com a senha correta, o agente **pergunta ao usuário local** se permite o controle. A pergunta tem recusa
   automática em 60 s.
5. Com a permissão concedida, o agente devolve sua própria prova (autenticação mútua). A faixa da janela fica
   vermelha e piscante: *"Esta máquina está sob controle remoto — Trabalho de SO — Controlador conectado:
   IP:porta"*.
6. Cada comando vira uma mensagem do protocolo e aparece na lista de atividade do indicador e no log.
7. A sessão termina de quatro formas:
   - o operador desconecta (`DESCONECTAR`);
   - o usuário local aciona o **kill switch** (o agente envia `ENCERRANDO` e fecha);
   - a rede cai;
   - o keepalive expira.

## 3. Protocolo de aplicação

A especificação completa está em [`PROTOCOLO.md`](PROTOCOLO.md). Esta seção resume as decisões que o
enunciado pede para documentar.

**Enquadramento.** O TCP entrega um fluxo de bytes: um `recv()` pode trazer meia mensagem ou duas mensagens
grudadas. Adotamos o *length-prefixing* recomendado: `[4 bytes: N, uint32 big-endian][N bytes de JSON
UTF-8]`. A função `receber_exato(sock, n)` acumula `recv_into` até completar exatamente `n` bytes. Os testes
`test_mensagem_fragmentada_byte_a_byte` e `test_mensagens_grudadas` exercitam os dois casos.

Um limite de 32 MiB por mensagem protege contra alocação abusiva. Distinguimos dois tipos de falha:

- **Erro de enquadramento** (tamanho absurdo, conexão caindo no meio de um quadro): é irrecuperável e
  encerra a conexão.
- **Corpo malformado** (JSON inválido, campos faltando): o quadro é descartado com resposta de erro e a
  sessão continua, porque o fluxo segue sincronizado.

**Envelope.** Seguimos o formato sugerido (`id`, `tipo`, `acao`, `args`, `timestamp`). Nas respostas,
acrescentamos `status`, `dados` ou `erro` e `parcial`. Os erros têm **códigos padronizados**, como
`NAO_ENCONTRADO`, `INTEGRIDADE` e `AUTENTICACAO_FALHOU`, e uma mensagem legível. O controlador decide o
tratamento pelo código, não pelo texto.

**Síncrono ou assíncrono.** Escolhemos o modelo **assíncrono com correlação pelo `id`**. O controlador mantém
uma tabela `id → callback`, e sua thread leitora entrega cada resposta ao callback certo, em qualquer ordem.
Com isso:

- um `EXEC` de 30 s não bloqueia o mouse;
- a interface nunca congela;
- uploads podem ter vários blocos "em voo".

Uma versão bloqueante (`requisitar`) é construída sobre a assíncrona com um `threading.Event`, para uso em
threads de trabalho.

**Texto ou binário.** Escolhemos JSON. Ele é legível nos logs e no Wireshark (com `--sem-tls`, o que é útil
para a apresentação) e é trivial de depurar. O custo é o base64 para dados binários (+33%), aceitável numa
LAN. A seção 10 discute o Protobuf/MessagePack como evolução.

**Fatiamento.** Arquivos trafegam em blocos de 256 KiB:

- **GET** usa respostas parciais (`parcial: true`) com o mesmo `id`.
- **PUT** usa a sequência `PUT → PUT_BLOCO* → PUT_FIM`, com até 8 blocos em voo (janela deslizante). Cada
  bloco carrega seu `offset`, e o agente rejeita blocos fora de sequência.

Na tela contínua, cada quadro é um **evento** `FRAME` com o `id` do comando que iniciou o fluxo. O quadro
contém **apenas o retângulo que mudou** (*dirty rectangle*), comprimido em JPEG.

## 4. Concorrência e sincronização

A concorrência aparece nos dois programas e é o ponto em que o projeto mais exercita a teoria de SO.

**No agente**, cada conexão tem uma thread própria. Dentro de uma sessão, a thread leitora recebe e despacha
cada comando para uma de quatro **faixas de execução**:

| Faixa | Threads | Ações | Por quê |
|---|---|---|---|
| `imediato` | a própria leitora | `PING`, `TELA_INICIAR/PARAR` | São instantâneas |
| `geral` | pool de 4 | `EXEC`, `SYSINFO`, `LS`, `GET`, `SCREENSHOT`, `PROCESSOS`… | Comandos lentos não bloqueiam os demais |
| `entrada` | **1** | `MOUSE_*`, `KEY` | A ordem importa: "pressionar → mover → soltar" fora de ordem vira outro gesto |
| `arquivos` | **1** | `PUT_*` | Os blocos precisam ser gravados em sequência |

As faixas são filas produtor/consumidor (`queue.Queue`) com threads *daemon*. O padrão **fila com um único
consumidor** garante a ordem FIFO sem nenhum lock adicional na lógica de entrada. O teste
`test_ordem_dos_eventos_de_entrada` envia 40 cliques assíncronos e confere a ordem.

Outras threads acompanham a sessão:

- uma **vigia**, que derruba a sessão após 90 s de silêncio;
- a **transmissora de tela**, que captura e envia quadros num laço com taxa controlada.

**Região crítica do socket.** Várias threads escrevem no mesmo socket: respostas, quadros de tela e blocos
de arquivo. Se duas chamadas `sendall` se intercalassem, os bytes de duas mensagens se misturariam e o
framing do outro lado quebraria. A classe `Canal` protege o envio com um `threading.Lock`, que é a região
crítica clássica. Apenas uma thread lê, então a leitura não precisa de lock. O estado compartilhado da
sessão (transferências, transmissor, processos filhos) é protegido por um `RLock`.

**Interface gráfica.** O Tkinter não é *thread-safe*: só a thread principal pode tocar nos widgets. Nos dois
programas, as threads de rede nunca chamam a interface diretamente. Elas enfileiram a chamada
(`na_gui(funcao, args)`), e a thread principal esvazia a fila a cada 30–100 ms via `after()`. É outro
produtor/consumidor e atende ao requisito não funcional *"a rede roda em thread separada da interface"*.

O consentimento é o caso mais interessante. A thread de rede do agente precisa **esperar** a resposta do
usuário. Ela enfileira o pedido de diálogo com um `threading.Event` e bloqueia em `event.wait(timeout)`. A
thread da interface mostra o diálogo e sinaliza o evento quando o usuário clica.

**No controlador**, cada agente conectado tem uma thread leitora e uma de keepalive. As transferências rodam em
threads de trabalho, e o progresso volta para a interface pela fila. Um **semáforo** de 8 vagas implementa a
janela deslizante do upload: cada bloco enviado consome uma vaga, e cada confirmação recebida pela thread
leitora libera uma.

## 5. Segurança do canal

**TLS.** O agente gera, na primeira execução, um certificado autoassinado ECDSA P-256 e exige TLS 1.2 ou
superior. Na prática, Python e OpenSSL negociam **TLS 1.3**, conforme a RFC 8446. Todo o tráfego, inclusive
o conteúdo da tela e dos arquivos, é cifrado. A chave privada é criada com permissão `600` em sistemas POSIX
e fica fora do repositório (`.gitignore`).

**Autenticação mútua por desafio-resposta.** Com um certificado autoassinado, o controlador não tem como
validar a identidade do agente por uma autoridade certificadora. A solução adotada combina um segredo
compartilhado com *channel binding*:

```
F       = SHA-256(certificado do agente)
prova_c = HMAC-SHA256(senha, rótulo | "controlador" | desafio_agente | desafio_controlador | F)
prova_a = HMAC-SHA256(senha, rótulo | "agente"      | desafio_agente | desafio_controlador | F)
```

- **A senha nunca trafega**, nem cifrada. Cada lado prova que a conhece.
- **Os desafios de 256 bits** impedem a reprodução (*replay*) de uma prova antiga.
- **O papel no HMAC** impede que a prova de um lado seja refletida como prova do outro.
- **`F` no HMAC vincula a autenticação ao canal TLS.** Um atacante no meio (MITM) precisaria apresentar o
  próprio certificado. Então `F` seria diferente para cada lado, as provas não bateriam, e a conexão cairia
  sem que o controlador precisasse confiar previamente no certificado.
- A comparação é feita em tempo constante (`hmac.compare_digest`).
- Contra força bruta, há 1,5 s de atraso após cada senha errada e bloqueio do IP após 5 falhas em 5 minutos.

**Controle de acesso.** O agente aceita **um** controlador por vez (`OCUPADO`) e recusa qualquer comando
anterior ao `AUTH` (`NAO_AUTENTICADO`, com desconexão). Além disso, mesmo com a senha certa, o acesso
depende do **clique em "Permitir"** na máquina do agente. É um segundo fator, físico, de consentimento.

**Limitações conhecidas.** A senha gerada tem cerca de 59 bits de entropia, mas uma senha fixa fraca
(`--senha 123`) poderia ser atacada offline por quem capturasse um handshake de um MITM. A solução
definitiva seria um protocolo PAKE (SRP, OPAQUE). O modo `--sem-tls` existe apenas para demonstrar no
Wireshark a diferença entre tráfego legível e cifrado. Nesse modo o agente mostra o aviso
"SEM TLS" na janela.

## 6. Ligação com os conceitos de Sistemas Operacionais

| Capacidade | Subsistema / conceito | Como aparece no código |
|---|---|---|
| Sockets, framing | E/S e comunicação entre processos em rede | `socket`, `recv_into` com buffer pré-alocado, `TCP_NODELAY` (desliga o algoritmo de Nagle), keepalive do TCP via `SIO_KEEPALIVE_VALS` / `TCP_KEEPIDLE`, `SO_EXCLUSIVEADDRUSE` |
| Rede + interface | Threads, regiões críticas, produtor/consumidor | `Canal` com lock, faixas de execução, `queue.Queue`, `Event`, `Semaphore`, `RLock` |
| EXEC (RF2) | Criação e término de processos, pipes | `subprocess.Popen` (= `CreateProcess` / `fork`+`exec`), `stdout`/`stderr` por pipes anônimos, código de saída, timeout com término da **árvore** de processos |
| Entrada (RF6–RF8) | Subsistema de entrada | `SendInput` (Windows), extensão XTest (X11), via `pynput` |
| Tela (RF9–RF10) | Subsistema de saída e vídeo | Leitura do framebuffer: `BitBlt` da GDI (Windows), `XGetImage`/XShm (X11), via `mss` |
| Arquivos (RF4–RF5) | Sistema de arquivos | `scandir`, `stat` (modo, inode, *timestamps*, uid/gid), atributos RHSA do NTFS, escrita em temporário + `fsync` + `os.replace` atômico |
| Informações (RF3, RF11) | Chamadas de sistema | `psutil`: `/proc` no Linux; `NtQuerySystemInformation`, PDH e WMI no Windows |
| Segurança | Proteção, controle de acesso | TLS, HMAC, permissões de arquivo da chave |

Alguns pontos merecem destaque.

**Processos.** Um processo filho não consegue alterar o diretório de trabalho do pai. Num shell real, o `cd`
é um comando *interno* do shell por isso mesmo. Como cada `EXEC` cria um processo novo, `cd pasta` sozinho
não teria efeito. O agente intercepta o `cd` e mantém o diretório **da sessão**, passando-o como `cwd` para
cada `CreateProcess`/`fork`.

O timeout também ilustra a hierarquia de processos. No Windows, o `python.exe` cria um `cmd.exe`, que cria o
programa pedido. Matar só o `cmd.exe` deixaria o neto órfão segurando os pipes, então o agente percorre a
árvore (`psutil.Process.children(recursive=True)`) e encerra todos os descendentes. O teste
`test_exec_timeout_mata_o_processo` verifica isso.

**Sistema de arquivos.** O upload grava num arquivo `.parcial`, chama `fsync` para forçar os dados do cache de
páginas do SO para o disco e só então faz `os.replace`. Essa renomeação é atômica dentro do mesmo sistema de
arquivos (`rename(2)` / `MoveFileEx`). Assim, o arquivo final nunca existe pela metade: ou está completo e
íntegro (SHA-256 conferido), ou não existe.

**Entrada e saída de vídeo.** As APIs de injeção são as mesmas que a tecnologia assistiva usa. Elas são
públicas e documentadas pelo próprio SO, sem driver nem hardware falso. O Windows marca cada evento
injetado com a flag `LLMHF_INJECTED`/`LLKHF_INJECTED`, o que permite a um observador distingui-lo de um evento
físico (ver Seção 8). A sequência Ctrl+Alt+Del (*Secure Attention Sequence*) não pode ser injetada por
nenhum programa de usuário, por proteção do próprio SO.

Um detalhe de vídeo foi a **escala de DPI do Windows**. Em telas com zoom de 125% ou 150%, um processo que
não se declara *DPI-aware* recebe coordenadas "virtualizadas". O cursor iria para o lugar errado e a captura
não bateria com as posições do mouse. O agente chama `SetProcessDpiAwareness(2)` antes de criar qualquer
janela.

**Tela contínua.** Transmitir a tela inteira a 8 quadros por segundo custaria vários MB/s. Usamos
*dirty rectangles*:

- o agente calcula a diferença entre o quadro atual e o anterior (`ImageChops.difference`);
- ele obtém a menor caixa que contém as mudanças e envia só ela, em JPEG;
- com a tela parada, o tráfego cai a zero;
- a cada 5 s vai um quadro completo, para corrigir eventuais divergências.

## 7. Robustez e requisitos não funcionais

- **Mensagens malformadas** recebem uma resposta de erro, e a sessão segue. Os argumentos de cada ação são
  validados (`_args.py`): tipo e faixa errados viram `ARGUMENTO_INVALIDO`, nunca uma exceção não tratada.
  Qualquer exceção inesperada dentro de uma ação vira `ERRO_INTERNO`, e a sessão continua.
- **A queda do controlador** é detectada por EOF/RST no socket, pelo keepalive do TCP ou pela vigia de 90 s.
  A limpeza é completa e idempotente:
  - para a transmissão de tela;
  - encerra as filas de execução;
  - **mata os processos filhos em execução**;
  - apaga os uploads incompletos;
  - **solta botões e teclas que tenham ficado pressionados** (ex.: queda no meio de um arraste);
  - libera a vaga para um novo controlador.
- **Desempenho.** `TCP_NODELAY` elimina o atraso de Nagle nos eventos pequenos de mouse e teclado. Os
  movimentos do mouse na tela remota são limitados a cerca de 25 por segundo, para não inundar a rede.
- **Observabilidade.** Os dois lados gravam `logs/<programa>_AAAA-MM-DD.log` com data e hora (ms), thread,
  origem, ação, `id` e argumentos resumidos. O conteúdo base64 é substituído pelo tamanho.
- **Portabilidade.** O agente roda em Windows e Linux (X11). Cada dependência de SO fica isolada:
  - entrada em `acoes/entrada.py`;
  - tela em `acoes/tela.py`;
  - informações em `acoes/sistema.py` (via `psutil`);
  - kill switch em `atalho.py`.

  No Wayland, injeção e captura dependem de portais com permissão do compositor, então essas ações retornam
  `ENTRADA_INDISPONIVEL`/`TELA_INDISPONIVEL`, e o restante funciona.

## 8. Análise ética e legal

### 8.1 O mesmo código, duas famílias

O Back Orifice (Cult of the Dead Cow, 1998) e o BO2K eram apresentados como ferramentas de administração
remota. O que os tornou infames foi o modo de operar:

- instalavam-se silenciosamente;
- escondiam-se da lista de processos;
- registravam-se para iniciar com o sistema;
- ofereciam captura de teclas;
- não davam nenhum sinal ao usuário da máquina.

Do ponto de vista do SO, o VNC, o RDP e o TeamViewer fazem as mesmas chamadas: `socket`/`accept`,
`SendInput`, `BitBlt`, `CreateProcess`. A diferença não é técnica. É de **projeto e de autorização**.

### 8.2 Como cada regra da Seção 3 foi implementada

| Regra inviolável | Implementação | Verificação |
|---|---|---|
| Ambiente controlado | Uso apenas nas máquinas do grupo, no laboratório ou no hotspot do grupo. Documentado no README | Procedimento |
| Consentimento explícito | Senha aleatória visível só na tela da máquina (quem está diante dela decide a quem passá-la) **e** diálogo "Permitir/Recusar" a cada conexão, com recusa automática em 60 s | `test_consentimento_negado` |
| Indicador visível | Janela *sempre no topo* com a faixa "Esta máquina está sob controle remoto — Trabalho de SO" e o IP:porta do controlador, piscando durante a sessão. Ela **se restaura sozinha** se for minimizada durante uma sessão e lista **cada comando** recebido. Mostra também "Transmissão de tela: ATIVA" quando a tela está sendo vista. **Sem interface gráfica, o agente se recusa a rodar** | Código em `agente/__main__.py` |
| Início manual | Só existe execução por duplo clique ou terminal. Nenhuma entrada de inicialização é criada | Inspeção do código |
| Desligamento local | Botão ENCERRAR; atalho global Ctrl+Shift+F12; fechar a janela; Ctrl+C no terminal. O controlador recebe o evento `ENCERRANDO`. Um temporizador garante o fim do processo em até 4 s mesmo que a interface trave | `test_agente_encerrado_avisa_o_controlador` |
| Registro (log) | Toda conexão, autenticação (sucesso e falha), consentimento e **todo comando** são gravados com data, hora e origem em `logs/agente_*.log` | Arquivo de log |

| Item proibido | Situação no projeto |
|---|---|
| Ocultação de processo, janela ou tráfego | Ausente. O processo é `python.exe` com console visível. A janela é obrigatória e não pode ser minimizada durante a sessão. O tráfego usa uma porta fixa e documentada |
| Persistência | Ausente. Nada é gravado no registro, em serviços, em tarefas agendadas ou na pasta de inicialização. "Desinstalar" é apagar a pasta |
| Evasão, ofuscação, empacotamento | Ausente. O código-fonte é distribuído aberto, sem empacotador (PyInstaller e similares não são usados) |
| Propagação | Ausente. Não há autocópia nem varredura de rede. O agente só responde a quem se conecta a ele |
| Disfarce | Ausente. Os nomes e títulos dizem exatamente o que o programa é ("AGENTE DE CONTROLE REMOTO — Trabalho de SO") |
| Coleta sorrateira, keylogging | Ausente. O agente **injeta** teclas, não as **lê**. No Windows, o atalho do kill switch usa `RegisterHotKey`: o SO só avisa o agente quando *aquela* combinação é pressionada, e nenhuma outra tecla chega ao programa. No Linux, o ouvinte do `pynput` apenas compara a combinação e não guarda nada. A captura de tela só ocorre dentro de uma sessão consentida e sinalizada |

### 8.3 Enquadramento legal

- **Lei nº 12.737/2012 (Lei Carolina Dieckmann).** Ela inseriu o **art. 154-A** no Código Penal, depois
  endurecido pela Lei nº 14.155/2021. O artigo tipifica *invadir dispositivo informático de uso alheio* para
  obter, adulterar ou destruir dados *sem autorização expressa ou tácita do usuário*, ou para instalar
  vulnerabilidades. O **§ 1º** pune também quem *produz, oferece, distribui, vende ou difunde* programa com
  o intuito de permitir essa conduta.

  O elemento central do tipo é a **ausência de autorização**. Um programa de controle remoto não é ilícito
  em si. Mas o § 1º mostra que o **projeto** do programa pode evidenciar a intenção. Recursos de ocultação,
  persistência e disfarce só têm utilidade se o usuário *não* souber que está sendo controlado, e por isso
  sinalizam esse intuito.

  Este projeto faz o oposto. A autorização fica registrada duas vezes (pelo repasse da senha e pelo clique
  em "Permitir"), e é **auditável** no log.
- **LGPD (Lei nº 13.709/2018).** Telas, arquivos e listas de processos podem conter dados pessoais de quem
  usa a máquina. Os princípios do art. 6º se aplicam:
  - **finalidade:** demonstração acadêmica;
  - **necessidade:** coletamos apenas o que o operador pede, sob demanda;
  - **transparência:** indicador e lista de atividade;
  - **segurança:** TLS e autenticação.

  Os logs registram comandos e caminhos, mas não o conteúdo dos arquivos nem as imagens, e devem ser
  apagados após a avaliação. Para a defesa, todas as máquinas pertencem ao grupo.

### 8.4 Reflexão

O exercício mostrou que a fronteira entre ferramenta e arma não está numa linha de código específica. Ela
está na soma de decisões: quem inicia o programa, quem sabe que ele está rodando, quem pode pará-lo e o que
fica registrado. Uma única linha a mais, como uma chave de registro em `Run` ou um `SW_HIDE` na janela,
transformaria este projeto no que o enunciado proíbe. Por isso tratamos essas decisões como requisitos
verificáveis.

## 9. Análise defensiva (lado azul)

Como um antivírus ou EDR enxergaria esta ferramenta? Os sinais abaixo estão mapeados para técnicas do
MITRE ATT&CK.

| Sinal observável | Técnica relacionada | Como distinguir uso legítimo de abuso |
|---|---|---|
| Processo não assinado escutando em `0.0.0.0:5000` (`netstat -ano`, `Get-NetTCPConnection`) | T1219 *Remote Access Software* | Aqui: porta documentada, janela visível, iniciado pelo usuário logado |
| `python.exe` → `cmd.exe` → `whoami`/`ipconfig`/`tasklist` | T1059 *Command and Scripting Interpreter*, T1082, T1057 | Correlação com sessão interativa e com o log do agente |
| Eventos de mouse/teclado com flag `INJECTED` em hooks de baixo nível | T1021 / uso remoto | Ferramentas legítimas também geram essa flag; o contexto (janela, consentimento) decide |
| `BitBlt` repetido da área de trabalho | T1113 *Screen Capture* | Aqui ocorre só com o indicador mostrando "Transmissão de tela: ATIVA" |
| Leitura e envio de arquivos pela conexão | T1005, T1041 *Exfiltration Over C2 Channel*, T1105 | Tamanho e destino dos fluxos; log do agente |
| Hook global de teclado (`SetWindowsHookEx(WH_KEYBOARD_LL)`) | T1056.001 *Keylogging* | **Evitado no Windows**: usamos `RegisterHotKey`, que não é hook |

Num malware, os sinais típicos seriam: chaves `Run`/`RunOnce`, serviços novos, *process hollowing*, janelas
ocultas, binários empacotados ou ofuscados e conexões *reversas* para um servidor externo (o malware chama
para fora em vez de escutar). **Nenhum desses sinais existe aqui**.

Um EDR provavelmente classificaria esta ferramenta como *PUA/RemoteAdmin* (software potencialmente indesejado
de acesso remoto). A classificação é correta: ela é legítima quando autorizada e perigosa fora desse
contexto. Para o defensor, a lição é monitorar **comportamento e contexto** (quem iniciou, se há sessão
interativa, se há persistência), e não APIs isoladas, porque as APIs são as mesmas.

## 10. Testes, resultados e limitações

**Testes automatizados.** São 49 testes com `unittest`, executados por `rodar_testes.bat`/`.sh`:

- **Framing** (fragmentado, grudado, tamanho absurdo, JSON e UTF-8 inválidos, envelope incompleto,
  EOF no meio): protegem a regra *"o agente não trava com mensagem malformada"*.
- **Segurança:** a prova muda com a senha, com o papel e com o certificado; desafios aleatórios; certificado
  gerado uma vez.
- **Integração** com o agente e o controlador reais sobre TLS em 127.0.0.1:
  - EXEC com stdout, stderr, código de saída, timeout e `cd`;
  - SYSINFO, LS e STAT;
  - upload e download de 1,3 MB com SHA-256;
  - hash adulterado descartado e bloco fora de ordem;
  - mouse e teclado, com uma API falsa que registra as chamadas;
  - ordem de 40 eventos assíncronos;
  - PROCESSOS e KILL;
  - captura e transmissão de tela.
- **Cenários adversos:** senha errada; consentimento negado; segundo controlador; comando antes do AUTH;
  queda abrupta ("puxar o cabo"); kill switch avisando o controlador.

**Testes manuais em rede local.** Seguem o [`ROTEIRO_DE_TESTE.md`](ROTEIRO_DE_TESTE.md). Medições do grupo,
a preencher após o ensaio no laboratório:

| Medida | Resultado |
|---|---|
| Latência de `PING` (ida e volta) na LAN | _[__ ms]_ |
| Tempo de `EXEC "hostname"` | _[__ ms]_ |
| Upload de arquivo de 100 MB | _[__ s · __ MB/s]_ |
| Tela contínua 75%, qualidade 55, Wi-Fi | _[__ atualizações/s · __ KB/s parado / em movimento]_ |

**Limitações e trabalhos futuros.**

- **Protocolo binário.** Trocar o JSON+base64 por MessagePack ou Protobuf reduziria o overhead dos blocos e
  dos quadros.
- **PAKE.** Usar SRP ou OPAQUE no lugar do HMAC tornaria seguras até senhas fracas.
- **Programas interativos.** O `EXEC` não suporta programas interativos (precisaria de um pseudo-terminal:
  ConPTY no Windows, `pty` no Linux).
- **Transferência de pastas** e retomada de transferências interrompidas.
- **Descoberta automática** de agentes na LAN por broadcast ou mDNS, sempre exigindo consentimento.
- **Wayland.** Suporte via `libei` e portais do xdg-desktop-portal, que já exigem consentimento do usuário
  pelo próprio compositor.
- **Concorrência no TLS.** Hoje uma thread lê e várias escrevem (com lock) no mesmo socket TLS. Funciona com
  o OpenSSL usado pelo Python, mas a alternativa mais rigorosa é um único laço de E/S com `selectors` ou
  `asyncio`.

## 11. Divisão do trabalho

| Integrante | Responsabilidades |
|---|---|
| _[nome 1]_ | Núcleo de rede e protocolo (`comum/protocolo.py`, framing, handshake), testes de protocolo |
| _[nome 2]_ | Capacidades do agente (EXEC, arquivos, entrada, tela, processos), indicador visível |
| _[nome 3]_ | Interface do controlador, segurança (TLS/HMAC), logs, relatório e análise ética |

## 12. Referências

- SILBERSCHATZ, A.; GALVIN, P. B.; GAGNE, G. *Fundamentos de Sistemas Operacionais*. 10. ed. LTC, 2022.
- TANENBAUM, A. S.; BOS, H. *Sistemas Operacionais Modernos*. 4. ed. Pearson, 2016.
- STEVENS, W. R.; FENNER, B.; RUDOFF, A. M. *Unix Network Programming, Vol. 1: The Sockets Networking API*.
  3. ed. Addison-Wesley, 2003.
- RESCORLA, E. *RFC 8446 — The Transport Layer Security (TLS) Protocol Version 1.3*. IETF, 2018.
- KRAWCZYK, H.; BELLARE, M.; CANETTI, R. *RFC 2104 — HMAC: Keyed-Hashing for Message Authentication*. IETF, 1997.
- BRASIL. Lei nº 12.737, de 30 de novembro de 2012; Código Penal, art. 154-A (redação da Lei nº 14.155/2021).
- BRASIL. Lei nº 13.709, de 14 de agosto de 2018 (Lei Geral de Proteção de Dados Pessoais).
- MICROSOFT. *SendInput*, *RegisterHotKey*, *SetProcessDpiAwareness*, *BitBlt* — documentação Win32.
- X.ORG. *XTEST Extension Protocol*. Documentação da extensão XTest.
- MITRE. *ATT&CK for Enterprise* — técnicas T1219, T1059, T1113, T1056.001, T1041.
- Documentação: Python `socket`, `ssl`, `subprocess`, `threading`; `psutil`; `pynput`; `mss`; `cryptography`.
