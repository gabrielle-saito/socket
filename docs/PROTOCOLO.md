# Especificação do Protocolo — versão 1

Este documento é o **contrato** entre o controlador e o agente. Os dois lados usam o mesmo código para
implementá-lo: [`comum/protocolo.py`](../comum/protocolo.py) e [`comum/seguranca.py`](../comum/seguranca.py).

## 1. Transporte

| Item | Escolha |
|---|---|
| Transporte | TCP/IP. Porta padrão **5000** (configurável) |
| Papéis | O **agente** escuta (servidor). O **controlador** conecta (cliente) |
| Cifragem | **TLS** (mínimo 1.2; na prática TLS 1.3), com certificado autoassinado ECDSA P-256 gerado pelo agente. O modo `--sem-tls` existe só para estudo |
| Sessões | Um agente atende **um** controlador por vez. Um controlador pode manter vários agentes |
| Socket | `TCP_NODELAY` (baixa latência para mouse e teclado) e keepalive do TCP |

## 2. Enquadramento (framing)

TCP entrega um fluxo de bytes, sem fronteiras entre mensagens. Cada mensagem é precedida pelo seu tamanho:

```
+----------------------------------+-------------------------------+
| 4 bytes: N (uint32, big-endian)  | N bytes: corpo JSON em UTF-8  |
+----------------------------------+-------------------------------+
```

- O receptor lê **exatamente 4 bytes** e depois **exatamente N bytes**, acumulando quantos `recv()` forem
  necessários. Assim, mensagens partidas em vários pedaços e mensagens grudadas são tratadas corretamente.
- **Limite de N:** 32 MiB. Um cabeçalho maior indica fluxo corrompido ou malicioso, e a conexão é **encerrada**,
  porque não há como ressincronizar.
- **Corpo inválido** (JSON ruim, UTF-8 ruim, campos faltando): o quadro é descartado e o receptor responde
  `MENSAGEM_MALFORMADA`. A conexão **continua**, porque o framing segue íntegro. Depois de 50 mensagens
  malformadas, a sessão é encerrada.

## 3. Envelope

Todas as mensagens são objetos JSON com estes campos:

| Campo | Tipo | Presente em | Descrição |
|---|---|---|---|
| `id` | string (≤128) | todas | UUID da requisição. A resposta repete o `id` do comando |
| `tipo` | `"comando"` \| `"resposta"` \| `"evento"` | todas | |
| `acao` | string (≤64) | todas | Ex.: `EXEC`, `LS`, `MOUSE_MOVE` |
| `timestamp` | string ISO-8601 UTC | todas | Ex.: `2026-10-28T14:30:00.123Z` |
| `args` | objeto | comando, evento | Argumentos |
| `status` | `"ok"` \| `"erro"` | resposta | |
| `dados` | objeto | resposta ok | Resultado |
| `erro` | `{"codigo","mensagem"}` | resposta erro | |
| `parcial` | `true` | resposta intermediária | Respostas em blocos (GET). A última resposta não tem `parcial` |

Exemplo de comando e resposta:

```json
{"id":"7f1c…","tipo":"comando","acao":"EXEC","args":{"cmd":"ipconfig","timeout":60},"timestamp":"2026-10-28T14:30:00.000Z"}
{"id":"7f1c…","tipo":"resposta","acao":"EXEC","status":"ok","dados":{"stdout":"…","stderr":"","codigo":0,"duracao":0.21,"cwd":"C:\\Users\\ana"},"timestamp":"…"}
```

### Decisões de projeto

- **Assíncrono, com correlação pelo `id`.** O controlador pode ter várias requisições "em voo". As respostas
  chegam na ordem em que terminam: um `EXEC` demorado não bloqueia um `MOUSE_MOVE`. Na prática, a thread
  leitora do controlador mantém uma tabela `id → callback`.
- **Ordem garantida onde importa.** No agente, as ações de mouse e teclado rodam numa fila de **uma** thread,
  na ordem exata de chegada (mover → pressionar → soltar). Os blocos de upload também. As demais ações rodam
  num pool de 4 threads.
- **Texto (JSON) e não binário.** JSON é legível no Wireshark (no modo `--sem-tls`) e nos logs, o que facilita
  a depuração e a didática. O custo é o base64 para dados binários (+33%), aceitável numa LAN.
- **Arquivos e imagens grandes são fatiados** em blocos de 256 KiB (antes do base64), sempre abaixo do limite
  de 32 MiB por mensagem.

## 4. Handshake de autenticação

Nenhum comando é aceito antes do handshake. Se a primeira mensagem do controlador não for `AUTH`, o agente
responde `NAO_AUTENTICADO` e derruba a conexão.

```
controlador                                         agente
    | ------------------- TCP connect -------------->  |
    | <================ handshake TLS ===============> |
    | <-- evento HELLO {versao, agente, desafio_a, tls} |   desafio_a: 256 bits aleatórios
    | --- comando AUTH {desafio_c, prova_c, controlador}>|   agente confere prova_c
    |                                                   |   agente pede "Permitir?" ao usuário local
    | <-- resposta AUTH ok {prova_a, agente:{…}} ------ |   controlador confere prova_a
    |                (sessão autenticada)               |
```

```
F       = SHA-256 do certificado TLS do agente (em DER), formatado "AA:BB:…" ("SEM-TLS" sem TLS)
prova_c = HMAC-SHA256(senha, "TRABALHO-SO-ADM-REMOTA-v1|controlador|desafio_a|desafio_c|F")
prova_a = HMAC-SHA256(senha, "TRABALHO-SO-ADM-REMOTA-v1|agente|desafio_a|desafio_c|F")
```

- **A senha nunca trafega**, nem mesmo dentro do TLS.
- **A autenticação é mútua.** O controlador também verifica que o agente conhece a senha.
- **Os papéis diferentes** (`controlador`/`agente`) impedem que uma prova seja refletida de volta.
- **Vínculo com o canal.** `F` entra no HMAC. Um intermediário (MITM) que apresente outro certificado faz
  as provas não baterem, mesmo que o controlador não valide a cadeia do certificado autoassinado.
- **Comparação em tempo constante** (`hmac.compare_digest`).
- **Proteção contra força bruta.** Senha errada causa 1,5 s de atraso antes da resposta. Depois de
  5 falhas em 5 minutos, o IP fica bloqueado (`BLOQUEADO`).

### Recusas antes da sessão

Em vez do HELLO, o agente pode enviar `{"tipo":"resposta","acao":"HELLO","status":"erro",…}` com o código
`OCUPADO` (já existe um controlador) ou `BLOQUEADO`, e fecha a conexão. Na resposta ao `AUTH`, os códigos
possíveis são `AUTENTICACAO_FALHOU`, `CONSENTIMENTO_NEGADO` e `OCUPADO`.

## 5. Ações

### Sessão (RF1)

| Ação | args | dados da resposta |
|---|---|---|
| `PING` | — | `{pong, hora}`. O controlador envia a cada 10 s; sem resposta em 40 s, a conexão é dada como morta. O agente encerra a sessão após 90 s sem nenhuma mensagem |
| `DESCONECTAR` | — | `{ate_logo}`. O agente encerra a sessão em seguida |

### Comandos e sistema (RF2, RF3, RF11)

| Ação | args | dados da resposta |
|---|---|---|
| `EXEC` | `cmd` (str), `timeout` (s, 1–3600, padrão 60), `aguardar` (bool, padrão true) | `stdout`, `stderr`, `codigo` (null se expirou), `expirou`, `truncado`, `duracao`, `pid`, `cwd` |
| `SYSINFO` | — | `hostname`, `usuario`, `so{sistema,release,versao,plataforma,arquitetura}`, `cpu{modelo,nucleos_fisicos,nucleos_logicos,uso_percentual,uso_por_nucleo,frequencia_mhz}`, `memoria{total,disponivel,usada,percentual}`, `swap`, `discos[]`, `inicializado_em`, `tempo_ligado_s`, `rede[]`, `telas[]`, `total_processos`, `agente_pid` |
| `PROCESSOS` | — | `processos[{pid,nome,usuario,cpu,memoria_mb,status,iniciado}]`, `total` |
| `KILL` | `pid`, `forcar` (bool) | `{pid, nome, encerrado, forcado}`. O agente recusa encerrar o próprio PID |

Mais detalhes sobre o `EXEC`:

- O comando roda no shell do SO: `cmd.exe` no Windows, `/bin/sh` no Linux.
- `cd <pasta>` (e `D:` no Windows) muda o **diretório da sessão**. O agente trata esse caso porque um
  processo filho não altera o diretório do pai.
- Com `aguardar: false`, o programa é aberto sem capturar a saída (ex.: `notepad`).
- Se o timeout estourar, a **árvore** de processos inteira é encerrada.
- A saída é limitada a 1 MiB por canal.

### Arquivos (RF4, RF5)

| Ação | args | dados da resposta |
|---|---|---|
| `LS` | `caminho` (vazio = pasta da sessão, `~` = pasta pessoal), `ocultos` (bool) | `caminho`, `pai`, `entradas[{nome,caminho,tipo,link,tamanho,modificado,permissoes,oculto,atributos?}]`, `raizes`, `separador`, `truncado` |
| `STAT` | `caminho`, `hash` (bool) | `tipo`, `tamanho`, `permissoes`, `modo_octal`, `criado`, `modificado`, `acessado`, `inode`, `dispositivo`, `links_rigidos`, `uid/gid/dono/grupo` (POSIX), `atributos` (Windows: RHSA), `sha256?` |
| `GET` | `caminho`, `bloco` (opcional) | **Várias respostas.** Parcial `{etapa:"inicio",nome,tamanho}`, depois parciais `{etapa:"bloco",seq,offset,dados(base64)}`, e por fim a resposta final `{etapa:"fim",tamanho,blocos,sha256}` |
| `PUT` | `diretorio` + `nome` (ou `caminho`), `tamanho`, `sobrescrever` | `{transferencia, destino, temporario}` |
| `PUT_BLOCO` | `transferencia`, `offset`, `dados` (base64) | `{recebido}`. O offset deve ser exatamente o próximo byte esperado (senão `FORA_DE_ORDEM`) |
| `PUT_FIM` | `transferencia`, `sha256` | `{caminho, tamanho, sha256}`, ou erro `INTEGRIDADE` com o arquivo descartado |
| `PUT_CANCELAR` | `transferencia` | `{cancelado}` |

**Integridade.**

- No GET, o controlador calcula o SHA-256 do que recebeu e compara com o enviado na resposta final.
- No PUT, o agente grava num arquivo `<nome>.<id>.parcial`, faz `fsync` e compara o SHA-256. Só então
  renomeia atomicamente (`os.replace`). Se algo der errado, o arquivo parcial é apagado.
- O controlador mantém até **8 blocos em voo** (janela deslizante). A ordem é garantida pelo TCP e pela fila
  de uma thread no agente.

### Entrada (RF6–RF8)

| Ação | args | dados da resposta |
|---|---|---|
| `MOUSE_MOVE` | `x`, `y`, `abs` (true = posição absoluta na tela; false = deslocamento) | `{x, y}`: posição final do cursor |
| `MOUSE_CLICK` | `botao` (`esq`\|`dir`\|`meio`), `duplo` (bool), `modo` (`clique`\|`pressionar`\|`soltar`), `x`,`y` opcionais | `{x, y, botao, modo, duplo}` |
| `MOUSE_SCROLL` | `dx`, `dy` (positivo = para cima/direita) | `{dx, dy}` |
| `KEY` | `{"texto": "olá"}` **ou** `{"combo": ["ctrl","c"]}` **ou** `{"tecla": "enter", "modo": "toque"\|"pressionar"\|"soltar"}` | `{digitados}`, `{combo}` ou `{tecla, modo}` |

Nomes de teclas aceitos: `ctrl shift alt altgr win/cmd/super enter esc tab space backspace delete insert home end
pageup pagedown up down left right capslock printscreen menu f1…f20`, além de qualquer caractere único
(`a`, `1`, `/`…). Também há apelidos em português: `espaco`, `apagar`, `cima`, `baixo`, `esquerda`, `direita`.

Numa combinação, as teclas são pressionadas em ordem e soltas em ordem inversa. A liberação é **garantida**
mesmo em caso de erro. Quando a sessão cai, botões e teclas que ficaram pressionados são soltos.

### Tela (RF9, RF10)

| Ação | args | dados da resposta |
|---|---|---|
| `SCREENSHOT` | `formato` (`png`\|`jpeg`), `qualidade` (10–95), `escala` (0.1–1), `monitor` (0 = todos, 1..n) | `{formato, imagem(base64), largura, altura, bytes, monitor{indice,left,top,largura,altura}, monitores}` |
| `TELA_INICIAR` | `fps` (1–30, padrão 8), `qualidade`, `escala` (padrão 0.75), `monitor` | `{fluxo, …}`. A partir daí o agente envia **eventos** `FRAME` com `id` = id deste comando |
| `TELA_PARAR` | — | `{parado}` |

Evento `FRAME` (agente → controlador):

```json
{"id":"<id do TELA_INICIAR>","tipo":"evento","acao":"FRAME","args":{
  "seq":12,"completo":false,"x":340,"y":96,"largura":220,"altura":40,
  "total_largura":1440,"total_altura":810,"formato":"jpeg","imagem":"<base64>",
  "monitor":{"indice":1,"left":0,"top":0,"largura":1920,"altura":1080}}}
```

O FRAME usa **dirty rectangles**:

- Cada quadro traz só o retângulo que mudou desde o anterior. O controlador "cola" o retângulo na posição
  `(x, y)` da sua cópia da tela.
- Se nada mudou, nada é enviado.
- A cada 5 s (ou quando a mudança passa de 60% da tela) vai um quadro `completo`.
- Para converter um clique na imagem em coordenada real, o controlador usa
  `x_tela = monitor.left + x_img · monitor.largura / total_largura`.

Outros eventos do agente:

- `TELA_ERRO {mensagem}`: falha na captura contínua.
- `ENCERRANDO {motivo}`: o agente está sendo encerrado (kill switch); a conexão fecha em seguida.

## 6. Códigos de erro

| Código | Significado |
|---|---|
| `AUTENTICACAO_FALHOU` | Senha incorreta |
| `CONSENTIMENTO_NEGADO` | O usuário da máquina do agente clicou em "Recusar" ou não respondeu em 60 s |
| `OCUPADO` | Já existe um controlador conectado |
| `BLOQUEADO` | IP bloqueado temporariamente por excesso de senhas erradas |
| `NAO_AUTENTICADO` | Comando enviado antes do `AUTH` |
| `MENSAGEM_MALFORMADA` | JSON ou envelope inválido |
| `ACAO_DESCONHECIDA` | `acao` não suportada |
| `ARGUMENTO_INVALIDO` | Argumento ausente, com tipo errado ou fora da faixa |
| `NAO_ENCONTRADO`, `PERMISSAO_NEGADA`, `NAO_E_DIRETORIO`, `E_DIRETORIO`, `JA_EXISTE`, `ERRO_ES` | Erros de sistema de arquivos |
| `TRANSFERENCIA_INVALIDA`, `FORA_DE_ORDEM`, `INTEGRIDADE` | Erros de transferência |
| `EXECUCAO_FALHOU` | Não foi possível criar o processo |
| `PROCESSO_NAO_ENCONTRADO` | PID inexistente |
| `ENTRADA_INDISPONIVEL`, `ENTRADA_FALHOU` | API de mouse ou teclado indisponível (ex.: Wayland) |
| `TELA_INDISPONIVEL` | Captura de tela indisponível (ex.: tela bloqueada, Wayland) |
| `TIMEOUT`, `DESCONECTADO` | Gerados localmente pelo controlador |
| `ERRO_INTERNO` | Exceção inesperada no agente. A sessão continua |
