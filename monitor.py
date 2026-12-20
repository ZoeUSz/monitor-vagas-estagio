"""
Roda o monitor inteiro em sequência: coletores (Gupy, e-mail e Jooble) -> triagem -> alertas no Telegram.

É este arquivo que o agendador (cron na Oracle Cloud) vai chamar, sem ninguém no terminal.
Tudo o que os três passos escrevem vai também para um arquivo de registro em logs/,
um arquivo por mês (ex.: logs/monitor-2026-12.log).

Como rodar (a partir da pasta raiz do projeto):
    python monitor.py
"""

import os
import subprocess
import sys
from datetime import datetime

from app.config import PASTA_LOGS, RAIZ  # também carrega o .env
from app.status import AGENTE_DO_MODULO, marcar  # mostra no escritório 2D quem está trabalhando

LIMITE_DE_TEMPO = 15 * 60  # segundos; se um passo travar, desiste dele depois de 15 minutos

# (nome que aparece no registro, módulo que o Python roda com "python -m")
PASSOS = [
    ("Coletor do Gupy", "app.coletores.gupy"),
    ("Coletor de alertas por e-mail", "app.coletores.email_alertas"),
    ("Coletor do Jooble", "app.coletores.jooble"),
    ("Triagem", "app.triagem.triagem"),
    ("Alertas no Telegram", "app.alertas.telegram"),
    ("Resumo do dia", "app.alertas.resumo"),  # só envia na última execução do dia
]


def registrar(arquivo_log, texto):
    """Escreve no terminal (se houver) e no arquivo de registro."""
    print(texto, flush=True)
    with open(arquivo_log, "a", encoding="utf-8") as log:
        log.write(texto + "\n")


def gravar_execucao(inicio, falhas):
    """Anota no banco que o monitor rodou, para o resumo do dia. Se o banco falhar, o trabalho continua."""
    try:
        from app.banco import conectar_banco
        with conectar_banco() as conexao:
            conexao.execute("INSERT INTO execucoes (iniciada_em, falhas) VALUES (%s, %s)", (inicio, ", ".join(falhas)))
    except Exception as erro:
        return f"[aviso] não consegui anotar a execução no banco: {erro}"
    return ""


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    PASTA_LOGS.mkdir(exist_ok=True)
    arquivo_log = PASTA_LOGS / f"monitor-{datetime.now():%Y-%m}.log"

    # Os passos usam UTF-8 mesmo quando a saída vai para um arquivo.
    ambiente = dict(os.environ, PYTHONIOENCODING="utf-8")

    registrar(arquivo_log, "\n" + "#" * 70)
    registrar(arquivo_log, f"# Execução iniciada em {datetime.now():%d/%m/%Y %H:%M:%S}")
    registrar(arquivo_log, "#" * 70)

    inicio = datetime.now().astimezone()
    falhas = []
    for nome, modulo in PASSOS:
        if modulo == "app.alertas.resumo":
            # O resumo conta também esta execução, então ela é anotada antes dele.
            aviso = gravar_execucao(inicio, falhas)
            if aviso:
                registrar(arquivo_log, f"\n{aviso}")
        if modulo in ("app.alertas.telegram", "app.alertas.resumo") and not os.getenv("TELEGRAM_BOT_TOKEN"):
            registrar(arquivo_log, f"\n>>> {nome}: pulado (TELEGRAM_BOT_TOKEN ainda vazio no .env)")
            continue
        if modulo == "app.coletores.email_alertas" and not os.getenv("EMAIL_USUARIO"):
            registrar(arquivo_log, f"\n>>> {nome}: pulado (EMAIL_USUARIO ainda vazio no .env)")
            continue
        if modulo == "app.coletores.jooble" and not os.getenv("JOOBLE_CHAVE"):
            registrar(arquivo_log, f"\n>>> {nome}: pulado (JOOBLE_CHAVE ainda vazio no .env)")
            continue

        registrar(arquivo_log, f"\n>>> {nome} ({modulo})")
        agente = AGENTE_DO_MODULO.get(modulo)
        marcar(agente, "trabalhando", f"{nome}...")
        try:
            resultado = subprocess.run(
                [sys.executable, "-m", modulo],
                cwd=RAIZ,  # roda sempre da raiz, para o "app" ser encontrado
                env=ambiente,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=LIMITE_DE_TEMPO,
            )
        except subprocess.TimeoutExpired:
            registrar(arquivo_log, f"!!! {nome} passou de {LIMITE_DE_TEMPO // 60} minutos e foi interrompido.")
            falhas.append(nome)
            marcar(agente, "erro", "demorou demais e foi interrompido")
            continue

        saida = (resultado.stdout or "") + (resultado.stderr or "")
        registrar(arquivo_log, saida.rstrip())
        linhas = [l.strip() for l in (resultado.stdout or "").splitlines() if l.strip()]
        resumo = linhas[-1] if linhas else "terminou"
        if resultado.returncode != 0:
            registrar(arquivo_log, f"!!! {nome} terminou com erro (código {resultado.returncode}).")
            falhas.append(nome)
            marcar(agente, "erro", resumo)
        else:
            marcar(agente, "parado", resumo)

    registrar(arquivo_log, f"\n# Fim em {datetime.now():%d/%m/%Y %H:%M:%S}. "
                           + ("Tudo certo." if not falhas else "Com erro em: " + ", ".join(falhas)))
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
