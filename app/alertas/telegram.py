"""
Alertas no Telegram (versão 1).

O que ele faz, em ordem:
1. Pega no banco as vagas aprovadas, com nota boa (NOTA_MINIMA_ALERTA no .env),
   inscrição ainda aberta e que ainda NÃO foram avisadas.
2. Manda uma mensagem no Telegram para cada uma (da maior nota para a menor),
   e logo abaixo o currículo adaptado e a carta de apresentação (Word e PDF).
3. Marca no banco que a vaga foi avisada, para nunca avisar a mesma vaga duas vezes.
4. Cada alerta tem os botões 👍 Me candidatei e 👎 Sem interesse. Quem responde aos
   cliques é o app/alertas/bot.py, que fica ligado o tempo todo.

Como rodar (depois do coletor e da triagem, a partir da pasta raiz do projeto):
    python -m app.alertas.telegram                     -> envia os alertas
    python -m app.alertas.telegram --sem-enviar        -> só mostra no terminal o que enviaria
    python -m app.alertas.telegram --teste             -> manda uma mensagem de teste
    python -m app.alertas.telegram --descobrir-chat-id -> mostra o seu chat_id

O token do bot e o chat_id ficam no arquivo .env (que não vai para o GitHub).
"""

import argparse
import html
import json
import os
import sys
import time
from datetime import date, timezone

import requests

from app import config  # noqa: F401  (carrega o .env)
from app.alertas.decisoes import DECISOES, PROXIMAS  # noqa: F401  (DECISOES também é usado por quem importa daqui)
from app.banco import conectar_ou_sair
from app.util import MODELOS, configurar_terminal, data_curta, nome_da_origem

URL_TELEGRAM = "https://api.telegram.org/bot{token}/{metodo}"
PAUSA_ENTRE_MENSAGENS = 1.0  # segundos; o Telegram limita mensagens seguidas para o mesmo chat
TENTATIVAS = 3


# ---------------------------------------------------------------------------
# Telegram
# ---------------------------------------------------------------------------

def chamar_telegram(token, metodo, dados=None, arquivos=None):
    """
    Chama a API do Telegram e devolve o campo 'result'. Tenta de novo se o Telegram pedir para esperar.
    "arquivos" é um dicionário {nome_do_campo: caminho} para enviar documentos.
    """
    url = URL_TELEGRAM.format(token=token, metodo=metodo)
    for tentativa in range(1, TENTATIVAS + 1):
        abertos = {}
        try:
            if arquivos:
                # Com arquivos o envio é em "multipart"; os arquivos são reabertos a cada tentativa.
                abertos = {campo: (caminho.name, open(caminho, "rb")) for campo, caminho in arquivos.items()}
                resposta = requests.post(url, data=dados or {}, files=abertos, timeout=120)
            else:
                resposta = requests.post(url, json=dados or {}, timeout=30)
            corpo = resposta.json()
        except (requests.RequestException, ValueError) as erro:
            if tentativa == TENTATIVAS:
                raise RuntimeError(f"falha de conexão com o Telegram: {erro}")
            time.sleep(5 * tentativa)
            continue
        finally:
            for _, arquivo in abertos.values():
                arquivo.close()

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


def enviar_mensagem(token, chat_id, texto, botoes=None):
    """Envia uma mensagem (com botões embaixo, se houver). Devolve a mensagem criada."""
    dados = {
        "chat_id": chat_id,
        "text": texto,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if botoes:
        dados["reply_markup"] = botoes
    return chamar_telegram(token, "sendMessage", dados)


def teclado_decisao(id_vaga, decisao=None):
    """
    Botões embaixo do alerta. O "callback_data" é o que o Telegram devolve no clique.
    Sem decisão: 👍 / 👎. Depois: a etapa atual com ✓, os botões da próxima etapa e ↩️ Desfazer.
    """
    proximas = [{"text": DECISOES[chave], "callback_data": f"{chave}:{id_vaga}"}
                for chave in PROXIMAS.get(decisao, [])]
    if decisao not in DECISOES:
        return {"inline_keyboard": [proximas]}
    linhas = [[{"text": f"{DECISOES[decisao]} ✓", "callback_data": f"nada:{id_vaga}"}]]
    if proximas:
        linhas.append(proximas)
    linhas.append([{"text": "↩️ Desfazer", "callback_data": f"desfazer:{id_vaga}"}])
    return {"inline_keyboard": linhas}


def enviar_documentos(token, chat_id, caminhos, legenda):
    """Envia vários arquivos agrupados numa mensagem só (o Telegram aceita de 2 a 10 por grupo)."""
    midias = []
    arquivos = {}
    for numero, caminho in enumerate(caminhos):
        campo = f"arquivo{numero}"
        arquivos[campo] = caminho
        midias.append({"type": "document", "media": f"attach://{campo}"})
    # A legenda vai no último arquivo, que é o que aparece embaixo do grupo.
    midias[-1]["caption"] = legenda
    chamar_telegram(token, "sendMediaGroup", {"chat_id": chat_id, "media": json.dumps(midias)}, arquivos)


def preparar_documentos(conexao, id_vaga):
    """
    Gera currículo e carta da vaga. Devolve a lista de arquivos, ou [] se não der
    (por exemplo, se o dados/curriculo.json não existir). Nunca derruba o alerta.
    """
    from app.curriculo import gerador
    from app.status import marcar

    if not gerador.ARQUIVO_DADOS.exists():
        print("  [aviso] sem dados/curriculo.json: alerta vai sem currículo e carta.")
        return []
    marcar("curriculo", "trabalhando", "escrevendo currículo e carta...")
    try:
        dados = gerador.carregar_dados()
        arquivos = gerador.gerar_para_vaga(conexao, dados, id_vaga)
        marcar("curriculo", "parado", "currículo e carta prontos")
        return arquivos
    except Exception as erro:
        print(f"  [aviso] não consegui gerar currículo e carta: {erro}")
        marcar("curriculo", "erro", "não consegui gerar os arquivos")
        return []


def enviar_apresentacao(token, chat_id, caminho):
    """Manda o texto curto da carta numa mensagem, pronto para copiar no campo "Apresente-se" da Gupy."""
    if not caminho.exists():
        return
    texto = caminho.read_text(encoding="utf-8").strip()
    mensagem = (f"✍️ <b>Texto para o campo \"Apresente-se\" da Gupy</b> ({len(texto)} de 1.500 caracteres). "
                f"Toque e segure para copiar:\n\n{html.escape(texto)}")
    try:
        enviar_mensagem(token, chat_id, mensagem)
    except RuntimeError as erro:
        print(f"  [aviso] não consegui enviar o texto da apresentação: {erro}")
    time.sleep(PAUSA_ENTRE_MENSAGENS)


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
    nota, area, titulo, empresa, modelo, cidade, estado, prazo, url, justificativa, fonte = vaga[1:]
    e = html.escape  # protege caracteres como < e & que quebrariam a formatação

    local = "Brasil (remoto)" if modelo == "remote" else f"{cidade} - {estado}"
    prazo_txt = data_curta(prazo.astimezone(timezone.utc).isoformat()) if prazo else "sem prazo informado"

    linhas = [
        f"🎯 <b>Nota {nota}/10</b> · {e(area or '-')}",
        f"<b>{e((titulo or '').strip())}</b>",
        f"🏢 {e(empresa or 'empresa não informada')}",
        f"📍 {e(local)} · {e(MODELOS.get(modelo, modelo or '?'))}",
        f"⏰ Inscrições até {prazo_txt}",
        f"🔎 Origem: {e(nome_da_origem(fonte))}",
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
               prazo_inscricao, url, justificativa, fonte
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


def marcar_como_avisada(conexao, id_vaga, id_mensagem=None):
    with conexao.cursor() as cursor:
        cursor.execute("UPDATE vagas SET notificada_em = now(), mensagem_telegram = %s WHERE id = %s",
                       (id_mensagem, id_vaga))
    conexao.commit()  # grava na hora: se cair no meio, as já enviadas não repetem


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    configurar_terminal()

    parser = argparse.ArgumentParser(description="Envia no Telegram as vagas novas com nota boa")
    parser.add_argument("--sem-enviar", action="store_true", help="só mostra no terminal o que seria enviado")
    parser.add_argument("--teste", action="store_true", help="manda uma mensagem de teste e sai")
    parser.add_argument("--descobrir-chat-id", action="store_true", help="mostra o chat_id de quem falou com o bot")
    args = parser.parse_args()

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
            print("Falta o TELEGRAM_CHAT_ID no .env. Rode: python -m app.alertas.telegram --descobrir-chat-id")
            sys.exit(1)

        if args.teste:
            enviar_mensagem(token, chat_id, "✅ Teste do monitor de vagas: o bot está funcionando!")
            print("Mensagem de teste enviada. Confira o Telegram.")
            return
    except RuntimeError as erro:
        print(f"Erro: {erro}")
        sys.exit(1)

    print("Alertas do Telegram iniciados.")
    conexao = conectar_ou_sair()

    vagas = buscar_vagas_para_avisar(conexao, nota_minima)
    print(f"Vagas novas com nota {nota_minima} ou mais para avisar: {len(vagas)}")

    enviadas = 0
    for vaga in vagas:
        mensagem = montar_mensagem(vaga)
        if args.sem_enviar:
            print("\n" + "-" * 70 + "\n" + mensagem)
            continue
        try:
            enviada = enviar_mensagem(token, chat_id, mensagem, teclado_decisao(vaga[0]))
        except RuntimeError as erro:
            print(f"Erro ao enviar '{vaga[3].strip()}': {erro}")
            break  # para aqui; as que faltaram serão enviadas na próxima execução
        marcar_como_avisada(conexao, vaga[0], enviada.get("message_id"))
        enviadas += 1
        from app.status import evento
        evento("telegram", f"📱 avisou: {vaga[3].strip()[:80]}")
        time.sleep(PAUSA_ENTRE_MENSAGENS)

        # Currículo e carta da vaga, logo abaixo do alerta. Se falhar, o alerta já foi.
        arquivos = preparar_documentos(conexao, vaga[0])
        if arquivos:
            try:
                enviar_documentos(token, chat_id, arquivos,
                                  "📎 Currículo e carta para revisar. PDF para anexar, .docx para editar.")
                print(f"  Currículo e carta enviados ({len(arquivos)} arquivos).")
            except RuntimeError as erro:
                print(f"  [aviso] não consegui enviar os arquivos: {erro}")
            time.sleep(PAUSA_ENTRE_MENSAGENS)
            enviar_apresentacao(token, chat_id, arquivos[0].parent / "Apresentacao_Gupy.txt")

    conexao.close()

    if args.sem_enviar:
        print("\nModo --sem-enviar: nada foi enviado nem marcado como avisado.")
    else:
        print(f"Alertas enviados: {enviadas} de {len(vagas)}.")
        if enviadas < len(vagas):
            sys.exit(1)


if __name__ == "__main__":
    main()
