"""
Configuração compartilhada por todos os scripts.

Descobre a pasta raiz do projeto e carrega o arquivo .env que fica nela.
Qualquer arquivo do projeto que fizer "from app import config" já tem o .env carregado.
"""

from pathlib import Path

from dotenv import load_dotenv

# app/config.py -> sobe uma pasta -> raiz do projeto
RAIZ = Path(__file__).resolve().parent.parent

ARQUIVO_ENV = RAIZ / ".env"
ARQUIVO_SCHEMA = RAIZ / "db" / "schema.sql"
PASTA_LOGS = RAIZ / "logs"

load_dotenv(ARQUIVO_ENV)
