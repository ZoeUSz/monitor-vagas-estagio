"""
Etapas da candidatura e como passar de uma para outra.

Usado pelo bot do Telegram e pelo escritório 2D, para os dois seguirem as mesmas regras.

Caminho de uma vaga:
    (nova) -> 👍 candidatei ou 👎 sem interesse
    candidatei   -> 🗣️ entrevista, ❌ reprovado ou 🔇 sem resposta
    sem_resposta -> 🗣️ entrevista ou ❌ reprovado (a empresa pode responder depois)
    entrevista   -> ✅ aprovado ou ❌ reprovado
↩️ Desfazer volta uma etapa. Cada mudança fica gravada em decisoes_historico, com a data.
"""

DECISOES = {
    "candidatei": "👍 Me candidatei",
    "sem_interesse": "👎 Sem interesse",
    "entrevista": "🗣️ Entrevista",
    "sem_resposta": "🔇 Sem resposta",
    "reprovado": "❌ Reprovado",
    "aprovado": "✅ Aprovado",
}

# Para onde dá para ir a partir de cada etapa (None = ainda não decidiu).
PROXIMAS = {
    None: ["candidatei", "sem_interesse"],
    "candidatei": ["entrevista", "reprovado", "sem_resposta"],
    "sem_resposta": ["entrevista", "reprovado"],
    "entrevista": ["aprovado", "reprovado"],
}

# Etapas em que você chegou a se candidatar (contam como candidatura no painel e no /candidatei).
CANDIDATURAS = ("candidatei", "entrevista", "sem_resposta", "reprovado", "aprovado")


class MudancaInvalida(Exception):
    """O botão clicado não vale mais (ex.: mensagem antiga, clique duplo)."""


def mudar_decisao(cursor, id_vaga, acao):
    """
    Aplica a ação ('desfazer' ou uma chave de DECISOES) na vaga, dentro da transação do cursor.
    Devolve (titulo, nova_decisao, mensagem_telegram) ou None se a vaga não existe.
    Levanta MudancaInvalida se a ação não sai da etapa atual.
    """
    cursor.execute("SELECT titulo, decisao, mensagem_telegram FROM vagas WHERE id = %s FOR UPDATE",
                   (id_vaga,))
    linha = cursor.fetchone()
    if linha is None:
        return None
    titulo, atual, id_mensagem = linha

    if acao == "desfazer":
        if atual is None:
            raise MudancaInvalida("Não há nada para desfazer.")
        # Apaga a última mudança e volta para a anterior (vagas antigas, sem histórico, voltam para vazio).
        cursor.execute("""
            DELETE FROM decisoes_historico
            WHERE id = (SELECT max(id) FROM decisoes_historico WHERE vaga_id = %s)
        """, (id_vaga,))
        cursor.execute("""
            SELECT decisao, em FROM decisoes_historico WHERE vaga_id = %s ORDER BY id DESC LIMIT 1
        """, (id_vaga,))
        anterior = cursor.fetchone()
        nova, quando = anterior if anterior else (None, None)
        cursor.execute("UPDATE vagas SET decisao = %s, decidida_em = %s WHERE id = %s",
                       (nova, quando, id_vaga))
    else:
        if acao not in PROXIMAS.get(atual, []):
            raise MudancaInvalida("Essa etapa já mudou. Use os botões da mensagem mais nova.")
        nova = acao
        cursor.execute("INSERT INTO decisoes_historico (vaga_id, decisao) VALUES (%s, %s)", (id_vaga, nova))
        cursor.execute("UPDATE vagas SET decisao = %s, decidida_em = now() WHERE id = %s", (nova, id_vaga))

    return titulo.strip(), nova, id_mensagem
