"""
Status dos agentes para o escritório 2D (app/painel).

Cada parte do monitor chama marcar("gupy", "trabalhando", "buscando vagas...") quando começa
e marcar("gupy", "parado", "12 vagas novas") quando termina. O painel lê a tabela agentes_status.

Se o banco não responder, nada quebra: o status é só um enfeite, o trabalho continua.
"""

import os

from app import config  # noqa: F401  (carrega o .env)

AGENTES = {
    # nome no banco: nome do bonequinho no escritório
    "gupy": "Gupy",
    "email": "Carteiro",
    "jooble": "Jooble",
    "triagem": "Triagem",
    "telegram": "Mensageiro",
    "curriculo": "Redator",
    "bot": "Bot",
}

# Qual agente cuida de cada passo do monitor.py
AGENTE_DO_MODULO = {
    "app.coletores.gupy": "gupy",
    "app.coletores.email_alertas": "email",
    "app.coletores.jooble": "jooble",
    "app.triagem.triagem": "triagem",
    "app.alertas.telegram": "telegram",
}

_conexao = None


def _conectar():
    global _conexao
    if _conexao is None or _conexao.closed:
        import psycopg
        _conexao = psycopg.connect(
            host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
            port=os.getenv("POSTGRES_PORT", "5432"),
            user=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            dbname=os.getenv("POSTGRES_DB"),
            connect_timeout=5,
            autocommit=True,
        )
    return _conexao


def evento(agente, texto):
    """Anota uma linha no painel "O que está acontecendo". Guarda só os últimos 7 dias."""
    global _conexao
    try:
        conexao = _conectar()
        conexao.execute("INSERT INTO eventos (agente, texto) VALUES (%s, %s)", (agente, (texto or "")[:160]))
        conexao.execute("DELETE FROM eventos WHERE criado_em < now() - interval '7 days'")
    except Exception:
        try:
            _conexao.close()
        except Exception:
            pass
        _conexao = None


def marcar(nome, estado, detalhe="", anotar=True):
    """
    Grava o estado de um agente. estado: 'trabalhando', 'parado' ou 'erro'.
    anotar=True também põe uma linha no painel de atividades (o bot não anota o "estou vivo").
    """
    global _conexao
    if not nome:
        return  # passo sem bonequinho no escritório (ex.: o resumo do dia)
    if anotar:
        evento(nome, ("⚠️ " if estado == "erro" else "") + (detalhe or estado))
    sql = """
        INSERT INTO agentes_status (nome, estado, detalhe, atualizado_em, ultimo_fim)
        VALUES (%(nome)s, %(estado)s, %(detalhe)s, now(), CASE WHEN %(estado)s = 'trabalhando' THEN NULL ELSE now() END)
        ON CONFLICT (nome) DO UPDATE SET
            estado = EXCLUDED.estado,
            detalhe = EXCLUDED.detalhe,
            atualizado_em = now(),
            ultimo_fim = COALESCE(EXCLUDED.ultimo_fim, agentes_status.ultimo_fim)
    """
    try:
        _conectar().execute(sql, {"nome": nome, "estado": estado, "detalhe": (detalhe or "")[:120]})
    except Exception:
        try:
            _conexao.close()
        except Exception:
            pass
        _conexao = None
