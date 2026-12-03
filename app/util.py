"""Funções pequenas usadas por vários scripts."""

import sys
import unicodedata

# Como o Gupy chama cada modelo de trabalho -> como mostramos.
MODELOS = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}


def configurar_terminal():
    """Garante acentos e emojis corretos no terminal do Windows e mostra cada linha na hora."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)


def normalizar(texto):
    """Deixa o texto em minúsculas e sem acentos, para comparar com facilidade."""
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return sem_acento.lower()


def data_curta(iso):
    """Converte '2026-12-03T12:01:10Z' em '03/12/2026'."""
    if not iso:
        return "-"
    ano, mes, dia = iso[:10].split("-")
    return f"{dia}/{mes}/{ano}"
