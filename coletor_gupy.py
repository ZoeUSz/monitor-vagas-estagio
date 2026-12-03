"""
Coletor de vagas de estágio do Gupy (versão 1).

O que ele faz, em ordem:
1. Busca vagas no portal público do Gupy (portal.gupy.io) para cada termo da lista.
2. Fica só com vagas do tipo ESTÁGIO.
3. Aplica os filtros: é de TI? o local serve? pede formado ou muita experiência?
4. Grava tudo no PostgreSQL. Se a vaga já existe no banco, ela é ignorada (não duplica).
5. Mostra no terminal só as vagas NOVAS que passaram nos filtros.

Como rodar:
    python coletor_gupy.py              -> coleta e grava no banco
    python coletor_gupy.py --sem-banco  -> só mostra no terminal (teste sem Docker)
    python coletor_gupy.py --mostrar-descartadas  -> mostra também o motivo dos descartes
    python coletor_gupy.py --todas      -> lista todas as vagas aprovadas que já estão no banco

Importante: a busca demora cerca de 1 minuto (são 22 termos com pausa entre eles).
Na segunda vez em diante só aparecem vagas NOVAS. Se não houver nenhuma, ele avisa.
"""

import argparse
import os
import re
import sys
import time
import unicodedata
from datetime import timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

# Endpoint público que o próprio site portal.gupy.io usa para listar vagas.
# Não é uma API oficial documentada: se a Gupy mudar, este endereço pode mudar.
URL_API = "https://portal.gupy.io/api/job-search/jobs"
VAGAS_POR_PAGINA = 100
MAX_PAGINAS_POR_TERMO = 5
PAUSA_ENTRE_REQUISICOES = 1.5  # segundos, para não sobrecarregar o site

TERMOS_BUSCA = [
    # Suporte
    "estágio suporte",
    "estágio suporte técnico",
    "estágio service desk",
    "estágio help desk",
    "estágio infraestrutura",
    "estágio TI",
    "estágio redes",
    "estagiário suporte",
    "service desk",
    "help desk",
    "suporte N1",
    "analista de suporte",
    # Cybersecurity
    "estágio segurança da informação",
    "estágio cybersecurity",
    "estágio cibersegurança",
    "estágio SOC",
    "segurança da informação",
    "cybersecurity",
    "SOC",
    "blue team",
    "pentest",
    "infosec",
]

# Só aceitamos este tipo de vaga.
TIPO_ESTAGIO = "vacancy_type_internship"

# Cidades aceitas para presencial ou híbrido (sem acento, minúsculas), todas em SP.
CIDADES_PROXIMAS = {
    "guaratingueta", "lorena", "aparecida", "potim",
    "cachoeira paulista", "piquete", "cruzeiro",
}
# Mais longe: aceita, mas avisa para conferir se o horário fecha com o ônibus.
CIDADES_VERIFICAR_HORARIO = {"pindamonhangaba", "taubate"}

# Palavras que, no TÍTULO, já indicam que a vaga é de TI.
PALAVRAS_TI_TITULO = [
    r"\bti\b", r"\bt\.i\.?\b", "tecnologia", "informatica", "computacao",
    "redes", "suporte tecnico", "help ?desk", "service ?desk", r"infraestrutura (de |e )?(ti|suporte|redes)",
    "seguranca da informacao", "ciberseguranca", "cyber", r"\bsoc\b", "secops",
    "pentest", "infosec", "blue team", r"\bn1\b", "sistemas",
]

# Quando o título é genérico (ex.: "Programa de Estágio"), a DESCRIÇÃO precisa ter
# pelo menos 2 destes termos técnicos. Palavras soltas como "tecnologia" ficam de fora
# de propósito, porque muita empresa se descreve como "de tecnologia" sem a vaga ser de TI.
PALAVRAS_TI_DESCRICAO = [
    "redes de computadores", r"\bredes\b", "suporte tecnico", "help ?desk", "service ?desk",
    "infraestrutura de ti", "seguranca da informacao", "ciberseguranca", "cyber",
    r"\bsoc\b", "pentest", "hardware", "servidor", "windows", "linux",
    "sistemas operacionais", "active directory", r"\bn1\b", "sistemas de informacao",
    "engenharia da computacao", "ciencia da computacao", "analise e desenvolvimento de sistemas",
]
MINIMO_TERMOS_DESCRICAO = 2

# Palavras que, no título, indicam outra área (mesmo tendo "suporte" ou "redes").
PALAVRAS_FORA_TI_TITULO = [
    "redes sociais", "comercial", "administrativ", "academic", "enfermagem", "farmacia",
    "marketing", r"\brh\b", "recursos humanos", "juridic", "financeir", "contab",
    "clinic", "vendas", "energia", "civil", "mecanic", "eletric",
]

# Sinais de que a vaga exige já ser formado (não serve para estágio).
PADROES_FORMADO = [
    r"ensino superior completo",
    r"superior completo",
    r"graduacao completa",
    r"ja formad[oa]",
    r"ser formad[oa]",
    r"recem[- ]formad[oa]",
    r"bacharelado completo",
]

# Sinais de experiência extensa.
PADROES_EXPERIENCIA_TEXTO = [r"solida experiencia", r"ampla experiencia", r"vasta experiencia"]
PADRAO_ANOS_EXPERIENCIA = re.compile(
    r"(\d+)\s*\+?\s*anos?\s+de\s+experiencia|experiencia\s+(?:minima\s+)?de\s+(\d+)\s*\+?\s*anos?"
)
ANOS_EXPERIENCIA_MAXIMO = 1  # acima disso, descarta


# ---------------------------------------------------------------------------
# Funções de apoio
# ---------------------------------------------------------------------------

def normalizar(texto):
    """Deixa o texto em minúsculas e sem acentos, para comparar com facilidade."""
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c))
    return sem_acento.lower()


def buscar_vagas(termo, sessao):
    """Busca todas as páginas de um termo no Gupy e devolve a lista de vagas."""
    vagas = []
    for pagina in range(MAX_PAGINAS_POR_TERMO):
        params = {"jobName": termo, "limit": VAGAS_POR_PAGINA, "offset": pagina * VAGAS_POR_PAGINA}
        try:
            resposta = sessao.get(URL_API, params=params, timeout=30)
            resposta.raise_for_status()
            dados = resposta.json()
        except (requests.RequestException, ValueError) as erro:
            print(f"  [aviso] falha ao buscar '{termo}' (página {pagina + 1}): {erro}")
            break

        lote = dados.get("data", [])
        vagas.extend(lote)

        total = dados.get("pagination", {}).get("total", 0)
        time.sleep(PAUSA_ENTRE_REQUISICOES)
        if len(lote) < VAGAS_POR_PAGINA or len(vagas) >= total:
            break
    return vagas


def avaliar_local(vaga):
    """Diz se o local serve. Devolve (serve, motivo)."""
    modelo = vaga.get("workplaceType") or ""
    cidade = normalizar(vaga.get("city"))
    estado = normalizar(vaga.get("state"))

    if modelo == "remote":
        return True, "remoto"

    em_sp = estado in ("sao paulo", "sp")
    if em_sp and cidade in CIDADES_PROXIMAS:
        return True, f"{modelo} em cidade próxima"
    if em_sp and cidade in CIDADES_VERIFICAR_HORARIO:
        return True, f"{modelo} em cidade mais longe (verificar horário)"

    return False, f"local fora da área ({vaga.get('city') or 'sem cidade'} - {vaga.get('state') or '?'}, {modelo})"


def avaliar_requisitos(texto_normalizado):
    """Procura sinais de 'precisa ser formado' ou 'muita experiência'. Devolve (serve, motivo)."""
    for padrao in PADROES_FORMADO:
        if re.search(padrao, texto_normalizado):
            return False, "exige formação concluída"

    for padrao in PADROES_EXPERIENCIA_TEXTO:
        if re.search(padrao, texto_normalizado):
            return False, "pede experiência extensa"

    for achado in PADRAO_ANOS_EXPERIENCIA.finditer(texto_normalizado):
        anos = int(achado.group(1) or achado.group(2))
        if anos > ANOS_EXPERIENCIA_MAXIMO:
            return False, f"pede {anos} anos de experiência"

    return True, ""


def eh_de_ti(titulo, descricao):
    """Decide se a vaga é de TI olhando primeiro o título e depois a descrição."""
    titulo_tem_ti = any(re.search(p, titulo) for p in PALAVRAS_TI_TITULO)
    titulo_fora_ti = any(re.search(p, titulo) for p in PALAVRAS_FORA_TI_TITULO)

    if titulo_fora_ti and not re.search(r"\bti\b", titulo):
        return False
    if titulo_tem_ti:
        return True

    termos_achados = sum(1 for p in PALAVRAS_TI_DESCRICAO if re.search(p, descricao))
    return termos_achados >= MINIMO_TERMOS_DESCRICAO


def avaliar_vaga(vaga):
    """Aplica todos os filtros. Devolve (aprovada, motivo)."""
    if vaga.get("type") != TIPO_ESTAGIO:
        return False, "não é estágio"

    titulo = normalizar(vaga.get("name"))
    descricao = normalizar(vaga.get("description"))
    texto = titulo + " " + descricao

    if not eh_de_ti(titulo, descricao):
        return False, "não parece ser de TI"

    serve, motivo_local = avaliar_local(vaga)
    if not serve:
        return False, motivo_local

    serve, motivo_req = avaliar_requisitos(texto)
    if not serve:
        return False, motivo_req

    return True, motivo_local


# ---------------------------------------------------------------------------
# Banco de dados
# ---------------------------------------------------------------------------

def conectar_banco():
    import psycopg  # importado aqui para o modo --sem-banco funcionar sem o pacote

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
    esquema = (Path(__file__).parent / "db" / "schema.sql").read_text(encoding="utf-8")
    with conexao.cursor() as cursor:
        cursor.execute(esquema)
    conexao.commit()
    return conexao


def salvar_vaga(conexao, vaga, termo, aprovada, motivo):
    """Grava a vaga. Devolve True se ela é nova, False se já estava no banco."""
    sql = """
        INSERT INTO vagas (fonte, id_externo, titulo, empresa, tipo, modelo_trabalho,
                           cidade, estado, url, descricao, publicada_em, prazo_inscricao,
                           termo_busca, aprovada, motivo)
        VALUES ('gupy', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (fonte, id_externo) DO NOTHING
        RETURNING id
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (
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


def listar_aprovadas_do_banco(conexao):
    """Mostra todas as vagas aprovadas que já estão gravadas, das mais novas para as mais antigas."""
    sql = """
        SELECT titulo, empresa, modelo_trabalho, cidade, estado, publicada_em,
               prazo_inscricao, url, motivo
        FROM vagas
        WHERE aprovada
        ORDER BY publicada_em DESC NULLS LAST
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql)
        linhas = cursor.fetchall()

    print("\n" + "=" * 70)
    print(f"VAGAS APROVADAS NO BANCO: {len(linhas)}")
    print("=" * 70)
    for numero, (titulo, empresa, modelo, cidade, estado, publicada, prazo, url, motivo) in enumerate(linhas, start=1):
        vaga = {
            "name": titulo, "careerPageName": empresa, "workplaceType": modelo,
            "city": cidade, "state": estado, "jobUrl": url,
            # O Gupy manda as datas em UTC; convertemos de volta para não "voltar um dia".
            "publishedDate": publicada.astimezone(timezone.utc).isoformat() if publicada else None,
            "applicationDeadline": prazo.astimezone(timezone.utc).isoformat() if prazo else None,
        }
        mostrar_vaga(numero, vaga, motivo or "")


# ---------------------------------------------------------------------------
# Saída no terminal
# ---------------------------------------------------------------------------

MODELOS = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}


def data_curta(iso):
    """Converte '2026-12-03T12:01:10Z' em '03/12/2026'."""
    if not iso:
        return "-"
    ano, mes, dia = iso[:10].split("-")
    return f"{dia}/{mes}/{ano}"


def mostrar_vaga(numero, vaga, motivo):
    modelo = MODELOS.get(vaga.get("workplaceType"), vaga.get("workplaceType") or "?")
    local = "Brasil (remoto)" if vaga.get("workplaceType") == "remote" else f"{vaga.get('city')} - {vaga.get('state')}"
    print(f"\n[{numero}] {vaga.get('name')}")
    print(f"    Empresa:   {vaga.get('careerPageName')}")
    print(f"    Local:     {local} | {modelo}")
    print(f"    Publicada: {data_curta(vaga.get('publishedDate'))} | Inscrições até: {data_curta(vaga.get('applicationDeadline'))}")
    if "verificar horário" in motivo:
        print("    ATENÇÃO:   cidade mais longe, confira se o horário fecha com o ônibus")
    print(f"    Link:      {vaga.get('jobUrl')}")


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    # Garante acentos corretos no terminal do Windows.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

    parser = argparse.ArgumentParser(description="Coletor de vagas de estágio do Gupy")
    parser.add_argument("--sem-banco", action="store_true", help="não usa o banco, só mostra no terminal")
    parser.add_argument("--mostrar-descartadas", action="store_true", help="lista as vagas de estágio descartadas e o motivo")
    parser.add_argument("--todas", action="store_true", help="só lista as vagas aprovadas que já estão no banco, sem buscar")
    args = parser.parse_args()

    load_dotenv(Path(__file__).parent / ".env")

    print("Coletor de vagas do Gupy iniciado.")

    conexao = None
    if not args.sem_banco:
        try:
            conexao = conectar_banco()
            print("Conectado ao banco de dados.")
        except Exception as erro:
            print(f"Não consegui conectar no banco: {erro}")
            print("Confira se o Docker está rodando (docker compose up -d) e se o arquivo .env existe.")
            print("Para testar sem banco: python coletor_gupy.py --sem-banco")
            sys.exit(1)

    if args.todas:
        if conexao is None:
            print("A opção --todas precisa do banco (não use junto com --sem-banco).")
            sys.exit(1)
        listar_aprovadas_do_banco(conexao)
        conexao.close()
        return

    sessao = requests.Session()
    sessao.headers.update({"User-Agent": "monitor-vagas-estagio/1.0 (uso pessoal)", "Accept": "application/json"})

    vistas = set()  # ids já processados nesta execução (o mesmo id aparece em vários termos)
    novas_aprovadas = []
    descartadas = []
    total_recebidas = 0
    ja_existiam = 0

    print(f"Buscando vagas no Gupy com {len(TERMOS_BUSCA)} termos (leva cerca de 1 minuto)...")
    for termo in TERMOS_BUSCA:
        vagas = buscar_vagas(termo, sessao)
        total_recebidas += len(vagas)
        print(f"  '{termo}': {len(vagas)} vagas")

        for vaga in vagas:
            if vaga.get("id") in vistas:
                continue
            vistas.add(vaga.get("id"))

            aprovada, motivo = avaliar_vaga(vaga)

            # Vagas que não são estágio nem vão para o banco, para não encher com vaga efetiva.
            if motivo == "não é estágio":
                continue

            nova = True
            if conexao is not None:
                nova = salvar_vaga(conexao, vaga, termo, aprovada, motivo)
                if not nova:
                    ja_existiam += 1

            if nova and aprovada:
                novas_aprovadas.append((vaga, motivo))
            elif nova and not aprovada:
                descartadas.append((vaga, motivo))

    if conexao is not None:
        conexao.commit()
        conexao.close()

    # Mais recentes primeiro.
    novas_aprovadas.sort(key=lambda item: item[0].get("publishedDate") or "", reverse=True)

    print("\n" + "=" * 70)
    print(f"VAGAS NOVAS QUE PASSARAM NOS FILTROS: {len(novas_aprovadas)}")
    print("=" * 70)
    for numero, (vaga, motivo) in enumerate(novas_aprovadas, start=1):
        mostrar_vaga(numero, vaga, motivo)
    if not novas_aprovadas:
        print("\nNenhuma vaga nova desde a última execução.")
        print("As vagas encontradas antes continuam no banco. Para ver todas: python coletor_gupy.py --todas")

    if args.mostrar_descartadas and descartadas:
        print("\n" + "-" * 70)
        print(f"ESTÁGIOS DESCARTADOS: {len(descartadas)}")
        print("-" * 70)
        for vaga, motivo in descartadas:
            print(f"  - {vaga.get('name')} ({vaga.get('careerPageName')}): {motivo}")

    print("\nResumo:")
    print(f"  Vagas recebidas (com repetições entre termos): {total_recebidas}")
    print(f"  Vagas diferentes analisadas: {len(vistas)}")
    print(f"  Estágios novos descartados pelos filtros: {len(descartadas)}")
    if conexao is not None:
        print(f"  Já estavam no banco (ignoradas): {ja_existiam}")
    else:
        print("  Modo --sem-banco: nada foi gravado.")


if __name__ == "__main__":
    main()
