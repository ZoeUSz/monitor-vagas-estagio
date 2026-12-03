# Monitor de vagas de estágio (suporte técnico e cybersecurity)

Coleta vagas de estágio, filtra por área e localização, grava num PostgreSQL (em Docker) sem repetir e mostra as novas no terminal.

## Arquivos

- `docker-compose.yml`: sobe o PostgreSQL em Docker.
- `.env.example`: modelo das configurações. Copie para `.env` e troque a senha.
- `db/schema.sql`: cria a tabela `vagas`. A regra `UNIQUE (fonte, id_externo)` impede vaga duplicada.
- `coletor_gupy.py`: o coletor do Gupy.
- `triagem.py`: dá uma nota de 0 a 10 para cada vaga aprovada, com justificativa, e mostra o ranking.
- `perfil.py`: as habilidades e os pesos que a triagem usa (sem dados pessoais).
- `alertas_telegram.py`: avisa no Telegram as vagas novas com nota boa, uma vez só por vaga.
- `monitor.py`: roda coletor, triagem e alertas em sequência e grava um registro em `logs/`. É o que o agendador chama.
- `requirements.txt`: bibliotecas Python.

## Passo a passo (Windows, no VS Code)

1. Instale o Docker Desktop e deixe ele aberto.
2. Crie o arquivo de configuração e troque a senha dentro dele:
   `copy .env.example .env`
3. Suba o banco:
   `docker compose up -d`
4. Crie o ambiente Python e instale as bibliotecas:
   `python -m venv .venv`
   `.venv\Scripts\activate`
   `pip install -r requirements.txt`
5. Rode o coletor:
   `python coletor_gupy.py`
   Na segunda vez, as vagas que já estão no banco não aparecem de novo.
6. Rode a triagem para ver as vagas por nota:
   `python triagem.py`
   Depois de mudar o `perfil.py`, recalcule tudo com `python triagem.py --refazer`.
   Para ver só as melhores: `python triagem.py --minimo 7`
7. Configure o Telegram (veja abaixo) e rode tudo de uma vez:
   `python monitor.py`

## Telegram

1. No Telegram, abra uma conversa com @BotFather, mande `/newbot`, escolha um nome e um usuário terminado em `bot`.
2. Copie o token que ele devolve para `TELEGRAM_BOT_TOKEN` no `.env`. O token é um segredo: nunca coloque no código.
3. Abra o seu bot novo e mande `/start`.
4. Rode `python alertas_telegram.py --descobrir-chat-id` e copie o número para `TELEGRAM_CHAT_ID` no `.env`.
5. Teste: `python alertas_telegram.py --teste`
6. A nota mínima para avisar fica em `NOTA_MINIMA_ALERTA` no `.env` (padrão 7).

Para testar sem Docker: `python coletor_gupy.py --sem-banco`
Para ver por que cada estágio foi descartado: `python coletor_gupy.py --mostrar-descartadas`

## Na Oracle Cloud (Linux)

Mesmos passos, trocando o passo 4 por `python3 -m venv .venv` e `source .venv/bin/activate`.
O banco só aceita conexão da própria máquina (127.0.0.1), então não precisa abrir porta no firewall.

## Sobre os termos de uso

O coletor usa o endereço público que o próprio site portal.gupy.io usa para listar vagas. Não é uma API oficial, então pode mudar sem aviso. O robots.txt do portal permite acesso e não achei proibição de coleta nos termos para candidatos, mas o coletor faz poucas requisições, com pausa entre elas, sem login e sem se candidatar sozinho. Indeed e Glassdoor não são raspados (os termos proíbem): eles entram depois pelos alertas de e-mail.
