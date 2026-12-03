"""
Conexão com o PostgreSQL (que roda no Docker).

Todos os scripts usam esta mesma função, então se um dia mudar o banco,
só este arquivo muda.
"""

import os
import re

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


def salvar_vaga(conexao, fonte, vaga, termo, aprovada, motivo):
    """
    Grava uma vaga de qualquer fonte. Devolve True se ela é nova, False se já estava no banco.
    "vaga" é um dicionário no formato do Gupy (name, careerPageName, city, jobUrl...),
    que os outros coletores também usam para reaproveitar os mesmos filtros.
    """
    sql = """
        INSERT INTO vagas (fonte, id_externo, titulo, empresa, tipo, modelo_trabalho,
                           cidade, estado, url, descricao, publicada_em, prazo_inscricao,
                           termo_busca, aprovada, motivo)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (fonte, id_externo) DO NOTHING
        RETURNING id
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (
            fonte,
            str(vaga.get("id")),
            vaga.get("name") or "",
            vaga.get("careerPageName"),
            vaga.get("type"),
            vaga.get("workplaceType"),
            vaga.get("city"),
            vaga.get("state"),
            vaga.get("jobUrl") or "",
            vaga.get("description"),
            vaga.get("publishedDate"),
            vaga.get("applicationDeadline"),
            termo,
            aprovada,
            motivo,
        ))
        return cursor.fetchone() is not None


def existe_em_outra_fonte(conexao, fonte, titulo, empresa):
    """
    True se a mesma vaga (mesmo título e empresa) já foi gravada por outra fonte.
    Serve para sites que juntam vagas de outros (Jooble repete vagas do Gupy),
    assim o Telegram não avisa a mesma vaga duas vezes.
    """
    if not titulo or not empresa:
        return False
    # Compara sem diferença de maiúsculas e espaços, e ignora o "Vagas " que o Gupy
    # põe na frente do nome da empresa ("Vagas Valgroup" = "Valgroup").
    sql = r"""
        SELECT 1 FROM vagas
        WHERE fonte <> %(fonte)s
          AND regexp_replace(lower(trim(titulo)), '\s+', ' ', 'g') = %(titulo)s
          AND regexp_replace(regexp_replace(lower(trim(empresa)), '\s+', ' ', 'g'),
                             '^(vagas|carreiras|oportunidades|trabalhe conosco) ', '') = %(empresa)s
        LIMIT 1
    """
    titulo = " ".join(titulo.lower().split())
    empresa = re.sub(r"^(vagas|carreiras|oportunidades|trabalhe conosco) ", "", " ".join(empresa.lower().split()))
    with conexao.cursor() as cursor:
        cursor.execute(sql, {"fonte": fonte, "titulo": titulo, "empresa": empresa})
        return cursor.fetchone() is not None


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
