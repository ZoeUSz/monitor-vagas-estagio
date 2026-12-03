"""
Conexão com o PostgreSQL (que roda no Docker).

Todos os scripts usam esta mesma função, então se um dia mudar o banco,
só este arquivo muda.
"""

import os

from app.config import ARQUIVO_SCHEMA


def conectar_banco():
    """Conecta no banco, cria/atualiza as tabelas (db/schema.sql) e devolve a conexão."""
    import psycopg  # importado aqui para o coletor rodar com --sem-banco mesmo sem o pacote

    conexao = psycopg.connect(
        # 127.0.0.1 e não "localhost": no Windows o "localhost" tenta primeiro o IPv6 (::1),
        # que o Docker não escuta, e o script fica parado esperando antes de tentar o IPv4.
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        dbname=os.getenv("POSTGRES_DB"),
        connect_timeout=10,  # se o banco não responder em 10 s, mostra o erro em vez de travar
    )
    esquema = ARQUIVO_SCHEMA.read_text(encoding="utf-8")
    with conexao.cursor() as cursor:
        cursor.execute(esquema)
    conexao.commit()
    return conexao


def conectar_ou_sair():
    """Conecta no banco; se não der, explica o problema e encerra o script."""
    import sys

    try:
        conexao = conectar_banco()
    except Exception as erro:
        print(f"Não consegui conectar no banco: {erro}")
        print("Confira se o Docker está rodando (docker compose up -d) e se o arquivo .env existe.")
        sys.exit(1)
    print("Conectado ao banco de dados.")
    return conexao
