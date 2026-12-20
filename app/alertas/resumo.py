"""
Resumo do dia no Telegram.

Uma vez por dia, na última execução (a partir das 20h), conta quantas vezes o monitor rodou,
quantas vagas novas achou e se alguma teve nota para virar alerta. Assim, um dia sem vaga boa
também manda notícia: se nem o resumo chegar, é sinal de problema.

O monitor.py chama este passo em toda execução; antes da hora, ou se o de hoje já foi, ele não faz nada.

Como rodar (a partir da pasta raiz do projeto):
    python -m app.alertas.resumo               -> envia, se já for a hora e o de hoje ainda não foi
    python -m app.alertas.resumo --sem-enviar  -> só mostra no terminal, a qualquer hora
"""

import argparse
import html
import os
import sys
from datetime import datetime

from app import config
from app.alertas.telegram import enviar_mensagem
from app.banco import conectar_banco
from app.util import configurar_terminal, nome_da_origem

HORA_PADRAO = 20
ARQUIVO_ULTIMO_ENVIO = config.PASTA_LOGS / "resumo_ultimo_envio.txt"


def ja_enviado(hoje):
    try:
        return ARQUIVO_ULTIMO_ENVIO.read_text(encoding="utf-8").strip() == hoje.isoformat()
    except OSError:
        return False


def buscar_numeros(conexao, inicio_do_dia):
    """Conta o que aconteceu desde a meia-noite."""
    with conexao.cursor() as cursor:
        cursor.execute("SELECT falhas FROM execucoes WHERE iniciada_em >= %s ORDER BY iniciada_em", (inicio_do_dia,))
        execucoes = [linha[0] for linha in cursor.fetchall()]
        cursor.execute("""
            SELECT fonte, count(*), count(*) FILTER (WHERE aprovada)
            FROM vagas WHERE coletada_em >= %s GROUP BY fonte ORDER BY count(*) DESC, fonte
        """, (inicio_do_dia,))
        fontes = cursor.fetchall()
        cursor.execute("SELECT count(*) FROM vagas WHERE notificada_em >= %s", (inicio_do_dia,))
        avisadas = cursor.fetchone()[0]
        cursor.execute("""
            SELECT nota, titulo, empresa, url FROM vagas
            WHERE coletada_em >= %s AND aprovada AND nota IS NOT NULL
            ORDER BY nota DESC, id LIMIT 1
        """, (inicio_do_dia,))
        melhor = cursor.fetchone()
    return {"execucoes": execucoes, "fontes": fontes, "avisadas": avisadas, "melhor": melhor}


def plural(quantidade, um, varios):
    return f"{quantidade} {um if quantidade == 1 else varios}"


def montar_resumo(numeros, hoje, nota_minima):
    e = html.escape
    execucoes = numeros["execucoes"]
    com_erro = [falhas for falhas in execucoes if falhas]
    novas = sum(total for _, total, _ in numeros["fontes"])
    aprovadas = sum(boas for _, _, boas in numeros["fontes"])

    linhas = [f"📊 <b>Resumo do dia {hoje:%d/%m}</b>", ""]
    rodou = f"Rodei {plural(len(execucoes), 'vez', 'vezes')}"
    if com_erro:
        passos = sorted({passo for falhas in com_erro for passo in falhas.split(", ")})
        linhas.append(f"⚠️ {rodou}, {len(com_erro)} com erro em: {e(', '.join(passos))}")
    else:
        linhas.append(f"✅ {rodou}, sem erros")

    linhas.append(f"🔎 {plural(novas, 'vaga nova', 'vagas novas')}, {aprovadas} no seu perfil")
    linhas += [f"   • {e(nome_da_origem(fonte))}: {total}" for fonte, total, _ in numeros["fontes"]]

    if numeros["avisadas"]:
        linhas.append(f"🎯 {plural(numeros['avisadas'], 'alerta enviado', 'alertas enviados')}")
    else:
        linhas.append(f"🎯 Nenhum alerta: nada com nota {nota_minima:g} ou mais")
        if numeros["melhor"]:
            nota, titulo, empresa, url = numeros["melhor"]
            linhas.append(f'   Melhor do dia: nota {nota} · <a href="{e(url, quote=True)}">{e(titulo.strip())}</a>'
                          f" · {e(empresa or 'empresa não informada')}")
    return "\n".join(linhas)


def main():
    configurar_terminal()
    parser = argparse.ArgumentParser(description="Manda no Telegram o resumo do dia")
    parser.add_argument("--sem-enviar", action="store_true", help="só mostra no terminal, a qualquer hora")
    args = parser.parse_args()

    agora = datetime.now().astimezone()
    hoje = agora.date()
    hora = int(os.getenv("RESUMO_HORA") or HORA_PADRAO)
    if not args.sem_enviar:
        if agora.hour < hora:
            print(f"Ainda não é hora do resumo (sai a partir das {hora}h).")
            return
        if ja_enviado(hoje):
            print("O resumo de hoje já foi enviado.")
            return

    try:
        conexao = conectar_banco()
        numeros = buscar_numeros(conexao, agora.replace(hour=0, minute=0, second=0, microsecond=0))
        conexao.close()
        texto = montar_resumo(numeros, hoje, float(os.getenv("NOTA_MINIMA_ALERTA") or 7))
    except Exception as erro:
        # Sem banco não há números, mas você precisa saber que algo quebrou.
        print(f"Não consegui ler o banco: {erro}")
        texto = (f"📊 <b>Resumo do dia {hoje:%d/%m}</b>\n\n"
                 "⚠️ Rodei, mas não consegui ler o banco de dados. Confira o servidor.")

    if args.sem_enviar:
        print(texto)
        return

    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        print("Faltam TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env.")
        sys.exit(1)
    try:
        enviar_mensagem(token, chat_id, texto)
    except RuntimeError as erro:
        print(f"Não consegui enviar o resumo: {erro}")
        sys.exit(1)
    config.PASTA_LOGS.mkdir(exist_ok=True)
    ARQUIVO_ULTIMO_ENVIO.write_text(hoje.isoformat(), encoding="utf-8")
    print("Resumo do dia enviado.")


if __name__ == "__main__":
    main()
