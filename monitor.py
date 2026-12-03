"""
Roda o monitor inteiro em sequência: coletor -> triagem -> alertas no Telegram.

É este arquivo que o agendador (cron na Oracle Cloud) vai chamar, sem ninguém no terminal.
Tudo o que os três scripts escrevem vai também para um arquivo de registro em logs/,
um arquivo por mês (ex.: logs/monitor-2026-12.log).

Como rodar:
    python monitor.py
"""

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

PASTA = Path(__file__).resolve().parent
PASTA_LOGS = PASTA / "logs"
LIMITE_DE_TEMPO = 15 * 60  # segundos; se um passo travar, desiste dele depois de 15 minutos

PASSOS = [
    ("Coletor do Gupy", "coletor_gupy.py"),
    ("Triagem", "triagem.py"),
    ("Alertas no Telegram", "alertas_telegram.py"),
]


def registrar(arquivo_log, texto):
    """Escreve no terminal (se houver) e no arquivo de registro."""
    print(texto, flush=True)
    with open(arquivo_log, "a", encoding="utf-8") as log:
        log.write(texto + "\n")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    load_dotenv(PASTA / ".env")
    PASTA_LOGS.mkdir(exist_ok=True)
    arquivo_log = PASTA_LOGS / f"monitor-{datetime.now():%Y-%m}.log"

    # Os scripts filhos usam UTF-8 mesmo quando a saída vai para um arquivo.
    ambiente = dict(os.environ, PYTHONIOENCODING="utf-8")

    registrar(arquivo_log, "\n" + "#" * 70)
    registrar(arquivo_log, f"# Execução iniciada em {datetime.now():%d/%m/%Y %H:%M:%S}")
    registrar(arquivo_log, "#" * 70)

    falhas = []
    for nome, script in PASSOS:
        if script == "alertas_telegram.py" and not os.getenv("TELEGRAM_BOT_TOKEN"):
            registrar(arquivo_log, f"\n>>> {nome}: pulado (TELEGRAM_BOT_TOKEN ainda vazio no .env)")
            continue

        registrar(arquivo_log, f"\n>>> {nome} ({script})")
        try:
            resultado = subprocess.run(
                [sys.executable, str(PASTA / script)],
                cwd=PASTA,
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
            continue

        saida = (resultado.stdout or "") + (resultado.stderr or "")
        registrar(arquivo_log, saida.rstrip())
        if resultado.returncode != 0:
            registrar(arquivo_log, f"!!! {nome} terminou com erro (código {resultado.returncode}).")
            falhas.append(nome)

    registrar(arquivo_log, f"\n# Fim em {datetime.now():%d/%m/%Y %H:%M:%S}. "
                           + ("Tudo certo." if not falhas else "Com erro em: " + ", ".join(falhas)))
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
