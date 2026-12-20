# Monitor de vagas de estágio (suporte técnico e cybersecurity)

Projeto pessoal que procura vagas de estágio para mim, todos os dias, sem eu precisar abrir site nenhum.
Ele coleta as vagas, descarta as que não servem, dá uma nota de 0 a 10 para cada uma e me avisa as
melhores no Telegram, já com um currículo e uma carta de apresentação adaptados para a vaga.
Roda sozinho, 4 vezes por dia, num servidor Linux que eu administro na Oracle Cloud.

![Escritório 2D dos agentes: cada parte do monitor é um boneco que vai para a sua sala quando está trabalhando](docs/painel.png)

## Como funciona

```mermaid
flowchart LR
    A[Gupy, Jooble e<br/>alertas por e-mail] --> B[Coleta e filtro<br/>área e cidade]
    B --> C[(PostgreSQL<br/>sem repetir vaga)]
    C --> D[Triagem<br/>nota de 0 a 10]
    D --> E[Telegram<br/>alerta + currículo + carta]
    E --> F[Botões 👍 / 👎 e etapas<br/>entrevista, reprovado, aprovado]
```

## O que eu pratiquei aqui

- **Linux e servidor em nuvem:** o monitor roda na Oracle Cloud, agendado no cron, com limite de memória por container.
- **Docker:** PostgreSQL e monitor em containers, com o banco aceitando conexão só da própria máquina.
- **Segurança:** senhas e tokens só no `.env` (fora do GitHub), painel preso em 127.0.0.1 e acessado por túnel SSH,
  dados pessoais do currículo fora do repositório.
- **Python:** coleta por API, leitura de e-mail por IMAP, triagem com pesos, geração de Word e PDF e um bot do Telegram.
- **Banco de dados:** PostgreSQL com chave única para não gravar a mesma vaga duas vezes.

**Tecnologias:** Python, PostgreSQL, Docker, Docker Compose, Linux (Oracle Cloud), cron, API do Telegram, IMAP, HTML/CSS/JavaScript.

---

## Estrutura

```
monitor-vagas-estagio/
├── monitor.py              # roda tudo em sequência (é o que o agendador chama)
├── app/
│   ├── config.py           # acha a pasta do projeto e carrega o .env
│   ├── banco.py            # conexão com o PostgreSQL
│   ├── util.py             # funções pequenas usadas por todos
│   ├── coletores/
│   │   ├── gupy.py         # busca vagas no Gupy e grava no banco
│   │   ├── email_alertas.py # lê os e-mails de alerta (LinkedIn, Indeed, Catho...) por IMAP
│   │   └── jooble.py       # busca no Jooble pela API oficial (chave grátis)
│   ├── triagem/
│   │   ├── triagem.py      # dá nota de 0 a 10 e justificativa
│   │   └── perfil.py       # suas habilidades e pesos (sem dados pessoais)
│   ├── alertas/
│   │   ├── telegram.py     # avisa as vagas boas no Telegram, com currículo e carta
│   │   └── bot.py          # responde aos botões 👍/👎 e aos comandos (fica sempre ligado)
│   ├── painel/
│   │   ├── servidor.py     # servidor web pequeno do escritório 2D
│   │   └── index.html      # a página com as salas e os bonecos
│   ├── status.py           # cada agente grava aqui se está trabalhando ou parado
│   └── curriculo/
│       └── gerador.py      # currículo adaptado (suporte ou cyber) e carta, em Word e PDF
├── dados/
│   └── curriculo.example.json  # modelo dos seus dados (o curriculo.json real fica fora do GitHub)
├── db/
│   └── schema.sql          # cria a tabela "vagas" (UNIQUE fonte + id impede duplicar)
├── Dockerfile              # imagem do monitor (usada no servidor)
├── docker-compose.yml      # sobe o PostgreSQL (e roda o monitor em container)
├── requirements.txt        # bibliotecas Python
├── .env.example            # modelo de configuração (o .env de verdade não vai pro GitHub)
├── logs/                   # registros de execução (criado sozinho, fora do GitHub)
└── saida/                  # currículos e cartas gerados (fora do GitHub)
```

Todos os comandos abaixo são rodados **na pasta raiz do projeto**.

## Passo a passo (Windows, no VS Code)

1. Instale o Docker Desktop e deixe ele aberto.
2. Crie o arquivo de configuração e troque a senha **antes** de subir o banco:
   `copy .env.example .env`
3. Suba o banco:
   `docker compose up -d`
4. Crie o ambiente Python e instale as bibliotecas:
   `python -m venv .venv`
   `.venv\Scripts\activate`
   `pip install -r requirements.txt`
5. Rode tudo de uma vez:
   `python monitor.py`

### Rodando cada parte separada

| O que | Comando |
|---|---|
| Coletar vagas do Gupy | `python -m app.coletores.gupy` |
| Coletar sem banco (teste) | `python -m app.coletores.gupy --sem-banco` |
| Ver por que estágios foram descartados | `python -m app.coletores.gupy --mostrar-descartadas` |
| Listar vagas aprovadas do banco | `python -m app.coletores.gupy --todas` |
| Ler os e-mails de alerta | `python -m app.coletores.email_alertas` |
| Ver o que ele achou em cada e-mail, sem gravar | `python -m app.coletores.email_alertas --diagnostico` |
| Buscar no Jooble | `python -m app.coletores.jooble` |
| Ver o que o Jooble acha, sem gravar | `python -m app.coletores.jooble --diagnostico` |
| Dar nota às vagas novas | `python -m app.triagem.triagem` |
| Ver só as melhores | `python -m app.triagem.triagem --minimo 7` |
| Recalcular notas depois de mudar o perfil | `python -m app.triagem.triagem --refazer` |
| Conferir a triagem com vagas de exemplo | `python -m app.triagem.exemplos` |
| Registrar vaga indicada (amigo, celular...) | `python -m app.coletores.manual dados/vagas_indicadas/arquivo.txt` |
| Ver a nota da vaga indicada, sem gravar | `python -m app.coletores.manual --teste dados/vagas_indicadas/arquivo.txt` |
| Ver o alerta sem enviar | `python -m app.alertas.telegram --sem-enviar` |
| Enviar os alertas (com currículo e carta) | `python -m app.alertas.telegram` |
| Ver o resumo do dia sem enviar | `python -m app.alertas.resumo --sem-enviar` |
| Ver os ids das vagas | `python -m app.curriculo.gerador --listar` |
| Gerar currículo e carta de uma vaga | `python -m app.curriculo.gerador --vaga 15` |
| Gerar só o currículo de uma área | `python -m app.curriculo.gerador --area suporte` |
| Carta que serve para qualquer vaga da área | `python -m app.curriculo.gerador --generica suporte` |

O `-m` diz ao Python para rodar o arquivo como parte do pacote `app`, assim um arquivo consegue usar o outro.

## Currículo adaptado

1. Copie `dados/curriculo.example.json` para `dados/curriculo.json` e preencha com os seus dados.
   Esse arquivo tem telefone e e-mail, por isso fica fora do GitHub.
2. Cada vaga boa recebe o currículo da área que a triagem marcou (suporte ou cybersecurity) e uma carta
   com o nome da empresa, da vaga e as habilidades que a vaga pede e você tem.
3. Os arquivos chegam no Telegram junto com o alerta e ficam salvos em `saida/`.
   Sempre revise antes de enviar: nada é enviado para empresa nenhuma automaticamente.

## Telegram

1. No Telegram, abra uma conversa com @BotFather, mande `/newbot`, escolha um nome e um usuário terminado em `bot`.
2. Copie o token que ele devolve para `TELEGRAM_BOT_TOKEN` no `.env`. O token é um segredo: nunca coloque no código.
3. Abra o seu bot novo e mande `/start`.
4. Rode `python -m app.alertas.telegram --descobrir-chat-id` e copie o número para `TELEGRAM_CHAT_ID` no `.env`.
5. Teste: `python -m app.alertas.telegram --teste`
6. A nota mínima para avisar fica em `NOTA_MINIMA_ALERTA` no `.env` (padrão 7).

### Resumo do dia

Na última execução do dia (a partir das 20h, ajustável em `RESUMO_HORA` no `.env`) chega um resumo: quantas vezes
o monitor rodou, se algum passo deu erro, quantas vagas novas achou e a melhor nota. Dia sem vaga boa também
manda notícia; se nem o resumo chegar, confira o servidor.

### Botões 👍 / 👎 e comandos

Cada alerta vem com **👍 Me candidatei** e **👎 Sem interesse**. A decisão fica gravada no banco
(colunas `decisao` e `decidida_em`). Vagas com 👎 somem do ranking da triagem e do `--todas`.
Clicou errado? Use **↩️ Desfazer**.

Comandos para mandar ao bot: `/pendentes` (vagas avisadas sem resposta, com os botões),
`/candidatei` (suas candidaturas marcadas) e `/ajuda`.

Quem responde aos cliques é o `app/alertas/bot.py`, que precisa ficar ligado o tempo todo:
- No PC, para testar: `python -m app.alertas.bot` (Ctrl+C para parar)
- No servidor: `sudo docker compose --profile bot up -d --build bot`

Deixe ligado em um lugar só (PC **ou** servidor): o Telegram entrega cada clique para um programa apenas.
Com o bot ligado, o `--descobrir-chat-id` não acha mensagens (o bot já leu todas).

## Alertas por e-mail

Sites como LinkedIn, Indeed, Glassdoor, Catho, Vagas.com, InfoJobs, Nube, Cia de Estágios e Cia de Talentos
não são raspados. Você cria alertas de vaga neles, os alertas chegam num Gmail só para isso, e o coletor
lê esses e-mails (somente leitura, sem marcar como lido).

1. Crie um Gmail novo (tipo "Para uso pessoal").
2. Ative a Verificação em duas etapas em https://myaccount.google.com/security
3. Gere uma senha de app em https://myaccount.google.com/apppasswords (16 letras).
4. No `.env`, preencha `EMAIL_USUARIO` com o Gmail novo e `EMAIL_SENHA_APP` com a senha de app.
5. Cadastre alertas de "estágio suporte", "estágio TI", "estágio segurança da informação" etc. em cada site, usando o Gmail novo.
6. Quando chegarem os primeiros e-mails, rode `python -m app.coletores.email_alertas --diagnostico` para conferir a leitura.

O coletor reconhece a cidade pela lista do IBGE (`app/coletores/municipios.txt`) e descarta vaga de fora da região,
como já faz com o Gupy. E-mails de confirmação ou resposta de candidatura são ignorados.

Vagas de e-mail vêm só com título, empresa e cidade. A triagem dá uma nota estimada e avisa para conferir os requisitos no link.

## Jooble

O Jooble junta vagas de vários sites e tem uma API oficial e gratuita.

1. Abra https://br.jooble.org/api/about, preencha o cadastro e receba a chave.
2. Coloque a chave em `JOOBLE_CHAVE` no `.env`. Ela é um segredo: nunca no código.
3. Teste: `python -m app.coletores.jooble --diagnostico`

A chave tem limite de uso, então o coletor faz só 4 buscas e roda no máximo uma vez a cada
`JOOBLE_INTERVALO_HORAS` (padrão 20 h). Vagas que já vieram do Gupy (mesmo título e empresa)
são gravadas como repetidas e não geram alerta de novo.

## Escritório 2D dos agentes

Uma página onde cada parte do monitor é um bonequinho. Quem está trabalhando vai para a sua sala e
senta no computador; quem está parado vai para a copa, o sofá ou o pingue-pongue; quem deu erro fica com um balão vermelho.

- Cada sala tem uma plaquinha numerada com o que fez hoje (no Bot: vagas esperando resposta).
- "O que está acontecendo" lista os últimos acontecimentos (tabela `eventos`, guarda 7 dias).
- Se há vaga avisada sem resposta, o Mensageiro espera na mesa dele com um balão 👍/👎. Clicar ali grava a
  decisão (igual ao botão do Telegram) e troca os botões da mensagem no Telegram também.
  Esse clique só é aceito vindo da própria página aberta em 127.0.0.1/localhost.
- Embaixo aparecem os números e as últimas vagas boas.

- No PC: `python -m app.painel.servidor` e abra http://127.0.0.1:8080 (ou http://127.0.0.1:8080/?demo=1 para ver os bonecos trabalhando com dados de mentira).
- No servidor: `sudo docker compose --profile painel up -d --build painel`. A porta fica presa em 127.0.0.1,
  então ninguém de fora acessa. Para ver do PC, abra um túnel SSH (deixe a janela aberta):
  `ssh -i <sua_chave> -L 8081:127.0.0.1:8080 ubuntu@<ip_do_servidor>` e abra http://127.0.0.1:8081

Cada passo do `monitor.py`, o gerador de currículo e o bot gravam o que estão fazendo na tabela `agentes_status`.

## Na Oracle Cloud (Linux)

No servidor o monitor roda dentro de um container (`Dockerfile`), então não precisa instalar Python nele.

1. `git clone https://github.com/ZoeUSz/monitor-vagas-estagio.git` e `cd monitor-vagas-estagio`
2. `cp .env.example .env` e preencha senha e Telegram **antes** de subir o banco.
3. `sudo docker compose up -d` (sobe só o banco, com pouca memória)
4. Teste: `sudo docker compose run --rm --build monitor`
5. Agende no cron (arquivo `/etc/cron.d/monitor-vagas`):
   `0 11,15,19,23 * * * root cd /home/ubuntu/monitor-vagas-estagio && docker compose run --rm --build monitor >> logs/cron.log 2>&1`
   (horários em UTC = 8h, 12h, 16h e 20h de Brasília)

O banco só aceita conexão da própria máquina (127.0.0.1), então não precisa abrir porta no firewall.
Banco e monitor têm limite de 256 MB de memória cada, para não atrapalhar outros serviços do servidor.

## Sobre os termos de uso

O coletor usa o endereço público que o próprio site portal.gupy.io usa para listar vagas. Não é uma API oficial, então pode mudar sem aviso. O robots.txt do portal permite acesso e não achei proibição de coleta nos termos para candidatos, mas o coletor faz poucas requisições, com pausa entre elas, sem login e sem se candidatar sozinho. Indeed, Glassdoor, LinkedIn e os outros sites não são raspados (vários proíbem nos termos): eles entram pelos alertas de e-mail que os próprios sites mandam.
