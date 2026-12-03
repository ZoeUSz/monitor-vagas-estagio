"""
Alertas no Telegram (versão 1).

O que ele faz, em ordem:
1. Pega no banco as vagas aprovadas, com nota boa (NOTA_MINIMA_ALERTA no .env),
   inscrição ainda aberta e que ainda NÃO foram avisadas.
2. Manda uma mensagem no Telegram para cada uma (da maior nota para a menor).
3. Marca no banco que a vaga foi avisada, para nunca avisar a mesma vaga duas vezes.

Como rodar (depois do coletor e da triagem):
    python alertas_telegram.py                     -> envia os alertas
    python alertas_telegram.py --sem-enviar        -> só mostra no terminal o que enviaria
    python alertas_telegram.py --teste             -> manda uma mensagem de teste
    python alertas_telegram.py --descobrir-chat-id -> mostra o seu chat_id

O token do bot e o chat_id ficam no arquivo .env (que não vai para o GitHub).
"""

import argparse
import html
import os
import sys
import time
from datetime import date, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

from coletor_gupy import MODELOS, conectar_banco, data_curta

URL_TELEGRAM = "https://api.telegram.org/bot{token}/{metodo}"
PAUSA_ENTRE_MENSAGENS = 1.0  # segundos; o Telegram limita mensagens seguidas para o mesmo chat
TENTATIVAS = 3


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

def chamar_telegram(token, metodo, dados=None):
    """Chama a API do Telegram e devolve o campo 'result'. Tenta de novo se o Telegram pedir para esperar."""
    url = URL_TELEGRAM.format(token=token, metodo=metodo)
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            resposta = requests.post(url, json=dados or {}, timeout=30)
            corpo = resposta.json()
        except (requests.RequestException, ValueError) as erro:
            if tentativa == TENTATIVAS:
                raise RuntimeError(f"falha de conexão com o Telegram: {erro}")
            time.sleep(5 * tentativa)
            continue

        if corpo.get("ok"):
            return corpo["result"]

        # 429 = muitas mensagens seguidas; o Telegram diz quantos segundos esperar.
        espera = corpo.get("parameters", {}).get("retry_after")
        if resposta.status_code == 429 and espera and tentativa < TENTATIVAS:
            time.sleep(espera + 1)
            continue

        descricao = corpo.get("description", "erro desconhecido")
        if resposta.status_code == 401:
            descricao += " (o TELEGRAM_BOT_TOKEN no .env está errado)"
        elif "chat not found" in descricao.lower():
            descricao += " (o TELEGRAM_CHAT_ID está errado, ou você ainda não mandou /start para o bot)"
        raise RuntimeError(f"o Telegram recusou: {descricao}")

    raise RuntimeError("o Telegram não respondeu depois de várias tentativas")


def enviar_mensagem(token, chat_id, texto):
    chamar_telegram(token, "sendMessage", {
        "chat_id": chat_id,
        "text": texto,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    })


def descobrir_chat_id(token):
    """Lista quem mandou mensagem para o bot recentemente, com o chat_id de cada um."""
    atualizacoes = chamar_telegram(token, "getUpdates")
    chats = {}
    for atualizacao in atualizacoes:
        mensagem = atualizacao.get("message") or atualizacao.get("edited_message") or {}
        chat = mensagem.get("chat")
        if chat:
            nome = chat.get("first_name") or chat.get("title") or chat.get("username") or "?"
            chats[chat["id"]] = nome

    if not chats:
        print("Nenhuma mensagem encontrada.")
        print("Abra o seu bot no Telegram, mande /start (ou qualquer mensagem) e rode este comando de novo.")
        return

    print("Chats que mandaram mensagem para o bot:")
    for chat_id, nome in chats.items():
        print(f"  chat_id = {chat_id}   ({nome})")
    print("\nCopie o número do seu chat para a linha TELEGRAM_CHAT_ID do arquivo .env.")


# ---------------------------------------------------------------------------
# Montagem da mensagem
# ---------------------------------------------------------------------------

def montar_mensagem(vaga):
    nota, area, titulo, empresa, modelo, cidade, estado, prazo, url, justificativa = vaga[1:]
    e = html.escape  # protege caracteres como < e & que quebrariam a formatação

    local = "Brasil (remoto)" if modelo == "remote" else f"{cidade} - {estado}"
    prazo_txt = data_curta(prazo.astimezone(timezone.utc).isoformat()) if prazo else "sem prazo informado"

    linhas = [
        f"🎯 <b>Nota {nota}/10</b> · {e(area or '-')}",
        f"<b>{e((titulo or '').strip())}</b>",
        f"🏢 {e(empresa or '-')}",
        f"📍 {e(local)} · {e(MODELOS.get(modelo, modelo or '?'))}",
        f"⏰ Inscrições até {prazo_txt}",
        "",
        f"{e(justificativa or '')}",
        "",
        f'<a href="{e(url, quote=True)}">Ver vaga e se candidatar</a>',
    ]
    return "\n".join(linhas)


# ---------------------------------------------------------------------------
# Banco de dados
# ---------------------------------------------------------------------------

def buscar_vagas_para_avisar(conexao, nota_minima):
    sql = """
        SELECT id, nota, area, titulo, empresa, modelo_trabalho, cidade, estado,
               prazo_inscricao, url, justificativa
        FROM vagas
        WHERE aprovada
          AND nota IS NOT NULL
          AND nota >= %s
          AND notificada_em IS NULL
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= %s)
        ORDER BY nota DESC, prazo_inscricao ASC NULLS LAST
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (nota_minima, date.today()))
        return cursor.fetchall()


def marcar_como_avisada(conexao, id_vaga):
    with conexao.cursor() as cursor:
        cursor.execute("UPDATE vagas SET notificada_em = now() WHERE id = %s", (id_vaga,))
    conexao.commit()  # grava na hora: se cair no meio, as já enviadas não repetem


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

    parser = argparse.ArgumentParser(description="Envia no Telegram as vagas novas com nota boa")
    parser.add_argument("--sem-enviar", action="store_true", help="só mostra no terminal o que seria enviado")
    parser.add_argument("--teste", action="store_true", help="manda uma mensagem de teste e sai")
    parser.add_argument("--descobrir-chat-id", action="store_true", help="mostra o chat_id de quem falou com o bot")
    args = parser.parse_args()

    load_dotenv(Path(__file__).parent / ".env")
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    nota_minima = float(os.getenv("NOTA_MINIMA_ALERTA") or 7)

    precisa_token = not args.sem_enviar
    if precisa_token and not token:
        print("Falta o TELEGRAM_BOT_TOKEN no arquivo .env. Crie o bot com o @BotFather e cole o token lá.")
        sys.exit(1)

    try:
        if args.descobrir_chat_id:
            descobrir_chat_id(token)
            return

        if precisa_token and not chat_id:
            print("Falta o TELEGRAM_CHAT_ID no .env. Rode: python alertas_telegram.py --descobrir-chat-id")
            sys.exit(1)

        if args.teste:
            enviar_mensagem(token, chat_id, "✅ Teste do monitor de vagas: o bot está funcionando!")
            print("Mensagem de teste enviada. Confira o Telegram.")
            return
    except RuntimeError as erro:
        print(f"Erro: {erro}")
        sys.exit(1)

    print("Alertas do Telegram iniciados.")
    try:
        conexao = conectar_banco()
    except Exception as erro:
        print(f"Não consegui conectar no banco: {erro}")
        print("Confira se o Docker está rodando (docker compose up -d) e se o arquivo .env existe.")
        sys.exit(1)

    vagas = buscar_vagas_para_avisar(conexao, nota_minima)
    print(f"Vagas novas com nota {nota_minima} ou mais para avisar: {len(vagas)}")

    enviadas = 0
    for vaga in vagas:
        mensagem = montar_mensagem(vaga)
        if args.sem_enviar:
            print("\n" + "-" * 70 + "\n" + mensagem)
            continue
        try:
            enviar_mensagem(token, chat_id, mensagem)
        except RuntimeError as erro:
            print(f"Erro ao enviar '{vaga[3].strip()}': {erro}")
            break  # para aqui; as que faltaram serão enviadas na próxima execução
        marcar_como_avisada(conexao, vaga[0])
        enviadas += 1
        time.sleep(PAUSA_ENTRE_MENSAGENS)

    conexao.close()

    if args.sem_enviar:
        print("\nModo --sem-enviar: nada foi enviado nem marcado como avisado.")
    else:
        print(f"Alertas enviados: {enviadas} de {len(vagas)}.")
        if enviadas < len(vagas):
            sys.exit(1)


if __name__ == "__main__":
    main()
