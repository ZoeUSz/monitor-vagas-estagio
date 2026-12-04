"""
Agente de triagem (versão 1, regras locais).

O que ele faz, em ordem:
1. Pega no banco as vagas aprovadas pelo coletor que ainda não têm nota.
2. Compara o título e a descrição de cada vaga com o seu perfil (arquivo perfil.py).
3. Calcula uma nota de 0 a 10, descobre a área (suporte, cybersecurity ou misto)
   e escreve uma justificativa curta dizendo o que pesou.
4. Grava nota, área e justificativa no banco.
5. Mostra no terminal o ranking das vagas que ainda estão com inscrição aberta.

Como rodar (depois do coletor, a partir da pasta raiz do projeto):
    python -m app.triagem.triagem              -> dá nota às vagas novas e mostra o ranking
    python -m app.triagem.triagem --refazer    -> recalcula a nota de TODAS (use depois de mudar o perfil.py)
    python -m app.triagem.triagem --minimo 6   -> mostra só vagas com nota 6 ou mais

Não usa internet nem API de IA: tudo roda na sua máquina, de graça.
"""

import argparse
import html
import re
from datetime import date, timezone

from app import config  # noqa: F401  (carrega o .env)
from app.banco import conectar_ou_sair
from app.triagem import perfil
from app.util import MODELOS, configurar_terminal, data_curta, nome_da_origem, normalizar

# Pontos que toda vaga aprovada já começa tendo (ela já passou nos filtros do coletor).
NOTA_BASE = 3.0

# Ajustes pelo local da vaga.
BONUS_CIDADE_PROXIMA = 1.0
BONUS_REMOTO = 0.5
AJUSTE_CIDADE_LONGE = -0.5

# Ajustes pelo título.
BONUS_TITULO_DA_AREA = 1.0
PALAVRAS_TITULO_DA_AREA = [
    r"suporte", r"help ?desk", r"service ?desk", r"infraestrutura",
    r"seguranca", r"cyber", r"\bsoc\b", r"redes", r"\bsupport\b", r"security",
]
# Título genérico: ganha o bônus só se a descrição não for de uma área fora do seu foco
# (ex.: "Estagiário de Tecnologia da Informação" que na verdade é vaga de IA).
PALAVRAS_TITULO_GENERICO = [r"\bti\b", r"\bt\.i\.?", r"tecnologia", r"\bit\b", r"informatica"]

# Ajustes pela data de formatura pedida na vaga.
BONUS_FORMATURA_OK = 0.5
PENALIDADE_FORMATURA = -2.5
PENALIDADE_TEMPO_RESTANTE = -1.5

# Vagas que chegam por e-mail costumam ter só título, empresa e cidade.
# Sem descrição não dá para contar habilidades, então elas recebem estes pontos
# no lugar (como se a vaga citasse algumas habilidades suas) e a justificativa avisa.
TAMANHO_MINIMO_DESCRICAO = 300
PONTOS_SEM_DESCRICAO = 2.5

NUMEROS_POR_EXTENSO ={"um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4}


# ---------------------------------------------------------------------------
# Regras de pontuação
# ---------------------------------------------------------------------------

def achou(padroes, texto):
    return any(re.search(p, texto) for p in padroes)


def pontuar_habilidades(texto):
    """Soma os pesos das habilidades que aparecem na vaga. Devolve (pontos, nomes)."""
    pontos = 0.0
    nomes = []
    for item in perfil.HABILIDADES:
        if achou(item["padroes"], texto):
            pontos += item["peso"]
            nomes.append(item["nome"])
    return min(pontos, perfil.TETO_HABILIDADES), nomes


def pontuar_faltando(texto):
    """Tira pontos pelo que a vaga pede e você ainda não tem. Devolve (pontos, nomes)."""
    pontos = 0.0
    nomes = []
    for item in perfil.REQUISITOS_FALTANDO:
        if achou(item["padroes"], texto):
            pontos += item["peso"]
            nomes.append(item["nome"])
    return pontos, nomes


def pontuar_fora_do_foco(texto):
    """
    Tira pontos quando a descrição é de uma área que você não quer (IA, dev, dados, ERP).
    Devolve (pontos, nomes, tira_bonus_titulo).
    """
    pontos = 0.0
    nomes = []
    tira_bonus = False
    for item in perfil.FORA_DO_FOCO:
        achados = sum(1 for p in item["padroes"] if re.search(p, texto))
        if achados >= item["minimo"]:
            pontos += item["peso"]
            nomes.append(item["nome"])
            tira_bonus = tira_bonus or item["tira_bonus_titulo"]
    return pontos, nomes, tira_bonus


def avaliar_formatura(texto):
    """
    Olha se a vaga fala de data de formatura ou de tempo que falta para formar.
    Devolve (pontos, aviso). O aviso fica vazio quando não há nada a dizer.
    """
    # Ex.: "previsão de formatura entre dez/2027 e dez/2028", "conclusão a partir de 2028"
    anos = []
    for trecho in re.finditer(r"(formatura|conclusao|formacao|graduacao)[^.;\n]{0,60}", texto):
        anos += [int(a) for a in re.findall(r"\b(20[2-3]\d)\b", trecho.group(0))]

    if anos:
        if perfil.ANO_FORMATURA in anos or min(anos) <= perfil.ANO_FORMATURA <= max(anos):
            return BONUS_FORMATURA_OK, ""
        texto_anos = "/".join(str(a) for a in sorted(set(anos)))
        return PENALIDADE_FORMATURA, f"a vaga cita formatura em {texto_anos} e você forma em {perfil.ANO_FORMATURA}"

    # Ex.: "faltar pelo menos 1 ano para concluir", "restando no mínimo 2 semestres"
    achado = re.search(
        r"(faltar|faltando|restar|restando)[^.;\n]{0,30}?\b(\d+|um|uma|dois|duas|tres|quatro)\s+(anos?|semestres?)",
        texto,
    )
    if achado:
        quantidade = achado.group(2)
        quantidade = int(quantidade) if quantidade.isdigit() else NUMEROS_POR_EXTENSO[quantidade]
        semestres = quantidade * 2 if achado.group(3).startswith("ano") else quantidade
        if semestres > perfil.SEMESTRES_RESTANTES:
            return PENALIDADE_TEMPO_RESTANTE, (
                f"a vaga pede que falte {quantidade} {achado.group(3)} para formar, "
                f"e você se forma no fim de {perfil.ANO_FORMATURA}"
            )

    return 0.0, ""


def avaliar_local(modelo, motivo_coletor):
    motivo = motivo_coletor or ""
    if modelo == "remote":
        return BONUS_REMOTO, "remoto"
    if "verificar horário" in motivo:
        return AJUSTE_CIDADE_LONGE, "cidade mais longe"
    if "cidade próxima" in motivo:
        return BONUS_CIDADE_PROXIMA, "cidade próxima"
    return 0.0, ""


def descobrir_area(texto):
    suporte = sum(1 for p in perfil.PALAVRAS_AREA["suporte"] if re.search(p, texto))
    cyber = sum(1 for p in perfil.PALAVRAS_AREA["cybersecurity"] if re.search(p, texto))
    if cyber >= 2 and suporte >= 2:
        return "misto"
    if cyber > suporte:
        return "cybersecurity"
    return "suporte"


def triar_vaga(titulo, descricao, modelo, motivo_coletor):
    """Calcula nota, área e justificativa de uma vaga."""
    titulo_n = normalizar(titulo)
    descricao_n = normalizar(html.unescape(descricao or ""))
    texto = titulo_n + " " + descricao_n

    nota = NOTA_BASE

    pontos_hab, tem = pontuar_habilidades(texto)
    sem_descricao = len(descricao_n) < TAMANHO_MINIMO_DESCRICAO
    if sem_descricao:
        pontos_hab = max(pontos_hab, PONTOS_SEM_DESCRICAO)
    nota += pontos_hab

    pontos_falta, falta = pontuar_faltando(texto)
    nota += pontos_falta

    pontos_fora, fora, tira_bonus = pontuar_fora_do_foco(texto)
    nota += pontos_fora

    if achou(PALAVRAS_TITULO_DA_AREA, titulo_n) or (achou(PALAVRAS_TITULO_GENERICO, titulo_n) and not tira_bonus):
        nota += BONUS_TITULO_DA_AREA

    pontos_local, texto_local = avaliar_local(modelo, motivo_coletor)
    nota += pontos_local

    pontos_formatura, aviso_formatura = avaliar_formatura(texto)
    nota += pontos_formatura

    nota = round(max(0.0, min(10.0, nota)), 1)

    partes = []
    if sem_descricao:
        partes.append("Nota estimada: a vaga veio sem descrição (só título), confira os requisitos no link.")
    else:
        partes.append("Bate: " + (", ".join(tem) if tem else "nenhuma habilidade citada na descrição") + ".")
    if falta:
        partes.append("Pede e você ainda não tem: " + ", ".join(falta) + ".")
    if fora:
        partes.append("Fora do seu foco: " + ", ".join(fora) + ".")
    if texto_local:
        partes.append("Local: " + texto_local + ".")
    if aviso_formatura:
        partes.append("Atenção: " + aviso_formatura + ".")

    return nota, descobrir_area(texto), " ".join(partes)


# ---------------------------------------------------------------------------
# Banco de dados
# ---------------------------------------------------------------------------

def triar_pendentes(conexao, refazer):
    filtro = "aprovada" if refazer else "aprovada AND nota IS NULL"
    with conexao.cursor() as cursor:
        cursor.execute(f"SELECT id, titulo, descricao, modelo_trabalho, motivo FROM vagas WHERE {filtro}")
        vagas = cursor.fetchall()

        boas = []
        for id_vaga, titulo, descricao, modelo, motivo in vagas:
            nota, area, justificativa = triar_vaga(titulo, descricao, modelo, motivo)
            cursor.execute(
                "UPDATE vagas SET nota = %s, area = %s, justificativa = %s, triada_em = now() WHERE id = %s",
                (nota, area, justificativa, id_vaga),
            )
            if nota >= 7:
                boas.append((nota, titulo.strip()))
    conexao.commit()
    if not refazer:
        # Mostra no painel do escritório 2D as vagas boas que acabaram de ganhar nota.
        from app.status import evento
        for nota, titulo in boas[:10]:
            evento("triagem", f"⭐ nota {nota}: {titulo[:80]}")
    return len(vagas)


def buscar_ranking(conexao, minimo):
    sql = """
        SELECT nota, area, titulo, empresa, modelo_trabalho, cidade, estado,
               prazo_inscricao, url, justificativa, fonte
        FROM vagas
        WHERE aprovada
          AND nota >= %s
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= %s)
          AND decisao IS DISTINCT FROM 'sem_interesse'   -- some do ranking quem você recusou (👎)
        ORDER BY nota DESC, prazo_inscricao ASC NULLS LAST
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (minimo, date.today()))
        return cursor.fetchall()


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    configurar_terminal()

    parser = argparse.ArgumentParser(description="Triagem das vagas: nota de compatibilidade com o currículo")
    parser.add_argument("--refazer", action="store_true", help="recalcula a nota de todas as vagas aprovadas")
    parser.add_argument("--minimo", type=float, default=0.0, help="mostra só vagas com nota maior ou igual a este valor")
    args = parser.parse_args()

    print("Triagem de vagas iniciada.")
    conexao = conectar_ou_sair()

    quantidade = triar_pendentes(conexao, args.refazer)
    if args.refazer:
        print(f"Notas recalculadas: {quantidade} vagas.")
    else:
        print(f"Vagas novas avaliadas: {quantidade}.")

    ranking = buscar_ranking(conexao, args.minimo)
    conexao.close()

    print("\n" + "=" * 70)
    print(f"RANKING DAS VAGAS COM INSCRIÇÃO ABERTA: {len(ranking)}")
    print("=" * 70)
    if not ranking:
        print("\nNenhuma vaga para mostrar. Rode o coletor primeiro: python -m app.coletores.gupy")

    for posicao, (nota, area, titulo, empresa, modelo, cidade, estado, prazo, url, justificativa, fonte) in enumerate(ranking, start=1):
        local = "Brasil (remoto)" if modelo == "remote" else f"{cidade} - {estado}"
        prazo_txt = data_curta(prazo.astimezone(timezone.utc).isoformat()) if prazo else "-"
        print(f"\n[{posicao}] Nota {nota}/10 | {area} | {titulo.strip()}")
        print(f"    Empresa:  {empresa or 'não informada'}")
        print(f"    Origem:   {nome_da_origem(fonte)}")
        print(f"    Local:    {local} | {MODELOS.get(modelo, modelo)}")
        print(f"    Inscrições até: {prazo_txt}")
        print(f"    Por quê:  {justificativa}")
        print(f"    Link:     {url}")


if __name__ == "__main__":
    main()
