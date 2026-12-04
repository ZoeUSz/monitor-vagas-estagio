"""
Bot do Telegram que responde aos botões dos alertas (versão 1).

O monitor roda de tempos em tempos (cron), mas os cliques podem acontecer a qualquer hora.
Por isso este programa fica ligado o tempo todo, perguntando ao Telegram se houve clique
("long polling": a pergunta fica esperando até 50 s por uma novidade, sem gastar quase nada).

O que ele faz:
1. 👍 Me candidatei  -> grava decisao = 'candidatei' no banco.
2. 👎 Sem interesse  -> grava decisao = 'sem_interesse' (a vaga some do ranking e do --todas).
3. ↩️ Desfazer       -> apaga a decisão e mostra os dois botões de novo.
4. Comandos que você pode mandar para o bot:
     /pendentes   -> vagas avisadas que você ainda não decidiu (com os botões)
     /candidatei  -> vagas em que você marcou que se candidatou
     /ajuda       -> lista os comandos

Só responde ao seu chat (TELEGRAM_CHAT_ID). Mensagens de outras pessoas são ignoradas.

Como rodar (a partir da pasta raiz do projeto):
    python -m app.alertas.bot
No servidor ele roda num container próprio, sempre ligado (veja o README).
"""

import html
import os
import sys
import time
from datetime import date

import requests

from app import config  # noqa: F401  (carrega o .env)
from app.alertas.telegram import DECISOES, URL_TELEGRAM, chamar_telegram, enviar_mensagem, teclado_decisao
from app.banco import conectar_banco
from app.status import evento, marcar
from app.util import configurar_terminal, nome_da_origem

ESPERA_POR_NOVIDADE = 50   # segundos que cada pergunta ao Telegram fica esperando
MAXIMO_PENDENTES = 15      # quantas vagas o /pendentes mostra de uma vez

AJUDA = (
    "🤖 <b>Comandos</b>\n"
    "/pendentes - vagas que você ainda não respondeu\n"
    "/candidatei - vagas em que você se candidatou\n"
    "/ajuda - esta lista\n\n"
    "Em cada alerta: 👍 Me candidatei ou 👎 Sem interesse."
)


def log(texto):
    print(f"[{time.strftime('%d/%m %H:%M:%S')}] {texto}", flush=True)


# ---------------------------------------------------------------------------
# Banco
# ---------------------------------------------------------------------------

class Banco:
    """Guarda a conexão e reconecta sozinho se o banco reiniciar."""

    def __init__(self):
        self.conexao = None

    def executar(self, sql, parametros=(), buscar=False):
        for tentativa in (1, 2):
            try:
                if self.conexao is None or self.conexao.closed:
                    self.conexao = conectar_banco()
                with self.conexao.cursor() as cursor:
                    cursor.execute(sql, parametros or None)
                    linhas = cursor.fetchall() if buscar else cursor.rowcount
                self.conexao.commit()
                return linhas
            except Exception as erro:
                log(f"erro no banco (tentativa {tentativa}): {erro}")
                try:
                    self.conexao.close()
                except Exception:
                    pass
                self.conexao = None
                if tentativa == 2:
                    raise
                time.sleep(3)


def gravar_decisao(banco, id_vaga, decisao):
    sql = """
        UPDATE vagas SET decisao = %s::text, decidida_em = CASE WHEN %s::text IS NULL THEN NULL ELSE now() END
        WHERE id = %s
        RETURNING titulo
    """
    linhas = banco.executar(sql, (decisao, decisao, id_vaga), buscar=True)
    return linhas[0][0].strip() if linhas else None


# ---------------------------------------------------------------------------
# Cliques nos botões
# ---------------------------------------------------------------------------

def tratar_clique(token, chat_id, banco, clique):
    def responder(texto):
        chamar_telegram(token, "answerCallbackQuery", {"callback_query_id": clique["id"], "text": texto})

    mensagem = clique.get("message") or {}
    if str(mensagem.get("chat", {}).get("id")) != chat_id:
        responder("Este bot é pessoal.")
        return

    acao, _, id_texto = (clique.get("data") or "").partition(":")
    if not id_texto.isdigit():
        responder("Botão desconhecido.")
        return
    id_vaga = int(id_texto)

    if acao == "nada":
        responder("Já está marcada. Use ↩️ Desfazer para mudar.")
        return
    if acao not in DECISOES and acao != "desfazer":
        responder("Botão desconhecido.")
        return

    decisao = None if acao == "desfazer" else acao
    titulo = gravar_decisao(banco, id_vaga, decisao)
    if titulo is None:
        responder("Não achei essa vaga no banco.")
        return

    # Troca os botões da própria mensagem para mostrar a decisão.
    try:
        chamar_telegram(token, "editMessageReplyMarkup", {
            "chat_id": chat_id,
            "message_id": mensagem["message_id"],
            "reply_markup": teclado_decisao(id_vaga, decisao),
        })
    except RuntimeError as erro:
        if "not modified" not in str(erro):
            log(f"não consegui trocar os botões: {erro}")

    responder("Decisão apagada." if decisao is None else f"Anotado: {DECISOES[decisao]}")
    log(f"vaga {id_vaga} ({titulo[:50]}): {decisao or 'desfeita'}")
    evento("bot", f"{DECISOES[decisao] if decisao else '↩️ desfeito'}: {titulo[:70]}")


# ---------------------------------------------------------------------------
# Comandos
# ---------------------------------------------------------------------------

def comando_pendentes(token, chat_id, banco):
    sql = """
        SELECT id, nota, titulo, empresa, url, fonte FROM vagas
        WHERE notificada_em IS NOT NULL AND decisao IS NULL
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= %s)
        ORDER BY nota DESC NULLS LAST, notificada_em
        LIMIT %s
    """
    vagas = banco.executar(sql, (date.today(), MAXIMO_PENDENTES), buscar=True)
    if not vagas:
        enviar_mensagem(token, chat_id, "🎉 Nenhuma vaga esperando resposta.")
        return
    enviar_mensagem(token, chat_id, f"📋 <b>{len(vagas)} vaga(s) esperando sua resposta:</b>")
    e = html.escape
    for id_vaga, nota, titulo, empresa, url, fonte in vagas:
        texto = (f"🎯 Nota {nota} · <b>{e(titulo.strip())}</b>\n🏢 {e(empresa or 'empresa não informada')}\n"
                 f"🔎 Origem: {e(nome_da_origem(fonte))}\n"
                 f'<a href="{e(url, quote=True)}">Ver vaga</a>')
        enviar_mensagem(token, chat_id, texto, teclado_decisao(id_vaga))
        time.sleep(0.5)


def comando_candidatei(token, chat_id, banco):
    sql = """
        SELECT titulo, empresa, decidida_em, url FROM vagas
        WHERE decisao = 'candidatei' ORDER BY decidida_em DESC LIMIT 30
    """
    vagas = banco.executar(sql, buscar=True)
    if not vagas:
        enviar_mensagem(token, chat_id, "Você ainda não marcou nenhuma candidatura.")
        return
    e = html.escape
    linhas = [f"👍 <b>Candidaturas marcadas: {len(vagas)}</b>", ""]
    for titulo, empresa, quando, url in vagas:
        linhas.append(f'• {quando:%d/%m} · <a href="{e(url, quote=True)}">{e(titulo.strip())}</a> · {e(empresa or "-")}')
    enviar_mensagem(token, chat_id, "\n".join(linhas))


def tratar_mensagem(token, chat_id, banco, mensagem):
    if str(mensagem.get("chat", {}).get("id")) != chat_id:
        return  # outra pessoa achou o bot: ignora
    comando = (mensagem.get("text") or "").strip().split("@")[0].split(" ")[0].lower()
    if comando == "/pendentes":
        comando_pendentes(token, chat_id, banco)
    elif comando == "/candidatei":
        comando_candidatei(token, chat_id, banco)
    elif comando in ("/ajuda", "/start", "/help"):
        enviar_mensagem(token, chat_id, AJUDA)


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def buscar_novidades(token, deslocamento):
    """Pergunta ao Telegram se houve clique ou mensagem. Espera até 50 s por uma novidade."""
    resposta = requests.post(
        URL_TELEGRAM.format(token=token, metodo="getUpdates"),
        json={"offset": deslocamento, "timeout": ESPERA_POR_NOVIDADE,
              "allowed_updates": ["message", "callback_query"]},
        timeout=ESPERA_POR_NOVIDADE + 15,
    )
    corpo = resposta.json()
    if not corpo.get("ok"):
        raise RuntimeError(corpo.get("description", "erro no getUpdates"))
    return corpo["result"]


def main():
    configurar_terminal()
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        print("Faltam TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.")
        sys.exit(1)

    # Mostra os comandos no menu "/" do Telegram.
    try:
        chamar_telegram(token, "setMyCommands", {"commands": [
            {"command": "pendentes", "description": "Vagas que você ainda não respondeu"},
            {"command": "candidatei", "description": "Vagas em que você se candidatou"},
            {"command": "ajuda", "description": "Lista os comandos"},
        ]})
    except RuntimeError as erro:
        log(f"não consegui cadastrar os comandos: {erro}")

    banco = Banco()
    deslocamento = None
    log("Bot ligado. Esperando cliques e comandos (Ctrl+C para parar).")
    while True:
        try:
            novidades = buscar_novidades(token, deslocamento)
        except Exception as erro:
            log(f"sem resposta do Telegram ({erro}); tento de novo em 10 s")
            time.sleep(10)
            continue

        for novidade in novidades:
            deslocamento = novidade["update_id"] + 1  # marca como lida, para não tratar duas vezes
            marcar("bot", "trabalhando", "anotando sua resposta...", anotar=False)
            try:
                if "callback_query" in novidade:
                    tratar_clique(token, chat_id, banco, novidade["callback_query"])
                elif "message" in novidade:
                    tratar_mensagem(token, chat_id, banco, novidade["message"])
            except Exception as erro:
                log(f"erro ao tratar uma novidade: {erro}")
        # "Estou vivo": o escritório 2D mostra o bot de plantão enquanto isto se repete.
        marcar("bot", "parado", "de plantão no Telegram", anotar=False)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBot parado.")
