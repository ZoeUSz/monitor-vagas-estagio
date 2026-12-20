"""
Coletor de vagas pelos e-mails de alerta (versão 1).

Por que por e-mail: sites como Indeed e Glassdoor proíbem robôs nos termos de uso.
Em vez de entrar no site, você cria alertas de vaga em cada site e o script só LÊ
os e-mails que chegam na sua caixa. Ler o seu próprio e-mail não viola nada.

O que ele faz, em ordem:
1. Entra na caixa de e-mail por IMAP (usuário e senha de app ficam no .env).
2. Lê os e-mails dos últimos dias que vieram dos sites conhecidos (LinkedIn, Indeed, Catho...).
3. Acha os links de vaga dentro de cada e-mail, com título, empresa e local que aparecem perto do link.
4. Aplica os mesmos filtros do Gupy (estágio, TI, cidade ou remoto, formado/experiência).
5. Grava no mesmo banco, sem duplicar. A triagem e o Telegram tratam essas vagas igual às do Gupy.

Como rodar (a partir da pasta raiz do projeto):
    python -m app.coletores.email_alertas                 -> lê os e-mails e grava no banco
    python -m app.coletores.email_alertas --diagnostico   -> mostra o que achou em cada e-mail, sem gravar
    python -m app.coletores.email_alertas --dias 30       -> olha os e-mails dos últimos 30 dias (padrão: 7)
"""

import argparse
import email
import hashlib
import imaplib
import os
import re
import sys
from datetime import date, timedelta
from email.header import decode_header, make_header
from html.parser import HTMLParser

from app import config  # noqa: F401  (carrega o .env)
from app.banco import conectar_banco, salvar_vaga
from app.coletores.gupy import (
    CIDADES_PROXIMAS, CIDADES_VERIFICAR_HORARIO, PALAVRAS_FORA_TI_TITULO, TIPO_ESTAGIO,
    avaliar_requisitos, eh_de_ti,
)
from app.coletores.locais import ler_local
from app.util import (
    configurar_terminal, desembrulhar_link, eh_link_temporario, empresa_pelo_link, normalizar,
)

DIAS_PADRAO = 7
TAMANHO_CONTEXTO = 220  # quantos caracteres depois do link usamos como "descrição" (empresa, local...)

# ---------------------------------------------------------------------------
# Fontes conhecidas
# ---------------------------------------------------------------------------
# remetentes: pedaços do endereço de quem manda o alerta.
# padroes_url: como é o link de uma vaga desse site; o grupo entre parênteses é o id da vaga.
# Se o link não bater com nenhum padrão, o id vira um "resumo" (hash) do título + empresa.
FONTES = [
    {"fonte": "linkedin", "nome": "LinkedIn", "remetentes": ["linkedin.com"],
     "padroes_url": [r"linkedin\.com/(?:comm/)?jobs/view/(\d+)"]},
    {"fonte": "indeed", "nome": "Indeed", "remetentes": ["indeed.com"],
     "padroes_url": [r"indeed\.com[^\s\"']*[?&]jk=([0-9a-f]+)", r"indeed\.com[^\s\"']*/viewjob\?[^\s\"']*jk=([0-9a-f]+)"]},
    {"fonte": "glassdoor", "nome": "Glassdoor", "remetentes": ["glassdoor.com"],
     "padroes_url": [r"glassdoor\.com[^\s\"']*[?&]jobListingId=(\d+)", r"glassdoor\.com[^\s\"']*_JV_[^\s\"']*?KO\d+,\d+_KE\d+,\d+\.htm\?jl=(\d+)"]},
    {"fonte": "vagas", "nome": "Vagas.com", "remetentes": ["vagas.com.br"],
     "padroes_url": [r"vagas\.com\.br/vagas/v(\d+)"]},
    {"fonte": "catho", "nome": "Catho", "remetentes": ["catho.com.br"],
     "padroes_url": [r"catho\.com\.br/vagas/[^\s\"']*?/(\d{5,})"]},
    {"fonte": "infojobs", "nome": "InfoJobs", "remetentes": ["infojobs.com.br"],
     "padroes_url": [r"infojobs\.com\.br/[^\s\"']*?__(\d+)\.aspx"]},
    {"fonte": "nube", "nome": "Nube", "remetentes": ["nube.com.br"],
     "padroes_url": [r"nube\.com\.br/[^\s\"']*?vaga[^\s\"']*?(\d{4,})"]},
    {"fonte": "ciadeestagios", "nome": "Cia de Estágios", "remetentes": ["ciadeestagios.com.br"],
     "padroes_url": [r"ciadeestagios\.com\.br/[^\s\"']*?vaga[^\s\"']*?(\d{3,})"]},
    {"fonte": "jobbol", "nome": "Jobbol", "remetentes": ["jobbol.com.br", "jobbol"],
     "padroes_url": [r"jobbol\.com\.br/vaga/[^\s\"'?#]*?(\d{4,})"]},
    {"fonte": "ciee", "nome": "CIEE", "remetentes": ["ciee.org.br"],
     "padroes_url": [r"ciee\.org\.br/[^\s\"']*?vaga[^\s\"']*?(\d{4,})"]},
    {"fonte": "ciadetalentos", "nome": "Cia de Talentos", "remetentes": ["ciadetalentos.com.br", "atsglobe", "globe"],
     "padroes_url": [r"(?:ciadetalentos|atsglobe)[^\s\"']*?(?:vaga|job)[^\s\"']*?(\d{3,})"]},
]

# Links que nunca são vaga (descadastrar, configurações, redes sociais...).
LINKS_IGNORADOS = re.compile(
    r"unsubscribe|descadastr|cancelar|preferenc|settings|configura|privacy|privacidade|"
    r"help|ajuda|facebook\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com|apps?\.apple|play\.google|mailto:",
    re.IGNORECASE,
)
# E-mails sobre uma candidatura que você JÁ fez (confirmação ou resposta da empresa). Não trazem vaga nova.
REMETENTES_DE_CANDIDATURA = ("indeedapply@indeed.com",)
ASSUNTOS_DE_CANDIDATURA = re.compile(
    r"^inscricao via indeed|\b(sua|tua) (candidatura|inscricao)\b|\bcandidatura (enviada|recebida|confirmada)|"
    r"\byour application\b|\bapplication (received|submitted|update)"
)
PALAVRAS_ESTAGIO = re.compile(r"estagi|intern\b|internship|trainee de ti", re.IGNORECASE)
PALAVRAS_REMOTO = re.compile(r"remot|home ?office|teletrabalho|anywhere", re.IGNORECASE)
PALAVRAS_HIBRIDO = re.compile(r"h[ií]brid|hybrid", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Leitura do HTML do e-mail
# ---------------------------------------------------------------------------

class LeitorDeLinks(HTMLParser):
    """Percorre o HTML e guarda, na ordem, os textos e os links (com o texto de dentro de cada link)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pedacos = []          # lista de ("texto", str) e ("link", href, texto_do_link)
        self._link_atual = None
        self._texto_link = []
        self._ignorar = 0          # dentro de <style> ou <script>

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._ignorar += 1
        elif tag == "a":
            self._link_atual = dict(attrs).get("href") or ""
            self._texto_link = []
        elif tag in ("br", "p", "div", "tr", "td", "li"):
            # Separador de "bloco". Vale também dentro de um link: alguns sites (Glassdoor)
            # põem o cartão inteiro da vaga (empresa, título, local) dentro de um só link.
            if self._link_atual is not None:
                self._texto_link.append(" | ")
            else:
                self.pedacos.append(("texto", " | "))

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self._ignorar = max(0, self._ignorar - 1)
        elif tag == "a" and self._link_atual is not None:
            texto = " ".join(" ".join(self._texto_link).split())
            texto = re.sub(r"(\s*\|\s*)+", " | ", texto).strip(" |")
            self.pedacos.append(("link", self._link_atual, texto))
            self._link_atual = None

    def handle_data(self, dados):
        if self._ignorar:
            return
        if self._link_atual is not None:
            self._texto_link.append(dados)
        else:
            self.pedacos.append(("texto", dados))


def texto_depois(pedacos, posicao):
    """Junta o texto que vem logo depois de um link (ali costumam estar empresa e local)."""
    partes = []
    for pedaco in pedacos[posicao + 1:]:
        if pedaco[0] == "link":
            if pedaco[2] and len(" ".join(partes)) > 20:
                break  # chegou no link da próxima vaga
            partes.append(pedaco[2])
        else:
            partes.append(pedaco[1])
        if len(" ".join(partes)) > TAMANHO_CONTEXTO:
            break
    texto = " ".join(" ".join(partes).split())
    texto = re.sub(r"(\s*\|\s*)+", " | ", texto).strip(" |")
    return texto[:TAMANHO_CONTEXTO]


# ---------------------------------------------------------------------------
# De e-mail para vagas
# ---------------------------------------------------------------------------

def identificar_fonte(remetente):
    remetente = (remetente or "").lower()
    for fonte in FONTES:
        if any(parte in remetente for parte in fonte["remetentes"]):
            return fonte
    return None


def eh_email_de_candidatura(remetente, assunto):
    """True se o e-mail é a confirmação ou a resposta de uma candidatura sua, e não um alerta de vaga."""
    remetente = (remetente or "").lower()
    if any(endereco in remetente for endereco in REMETENTES_DE_CANDIDATURA):
        return True
    return bool(ASSUNTOS_DE_CANDIDATURA.search(" ".join(normalizar(assunto).split())))


def id_da_vaga(fonte, href, titulo, contexto):
    for padrao in fonte["padroes_url"]:
        achado = re.search(padrao, href, re.IGNORECASE)
        if achado:
            return achado.group(1)
    # Sem id no link: usa um resumo do título + começo do contexto (empresa), sempre igual para a mesma vaga.
    base = normalizar(titulo) + "|" + normalizar(contexto.split("|")[0])[:60]
    return "h" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def parece_link_de_vaga(fonte, href, texto):
    if not href.startswith("http") or LINKS_IGNORADOS.search(href):
        return False
    if any(re.search(p, href, re.IGNORECASE) for p in fonte["padroes_url"]):
        return True
    # Sem padrão conhecido: aceita se o texto do link parece título de vaga.
    texto = normalizar(texto)
    return len(texto) >= 8 and bool(PALAVRAS_ESTAGIO.search(texto) or re.search(r"\bti\b|suporte|seguran|analista|tecnico", texto))


def cidade_da_regiao(texto):
    """Nome da cidade da sua região citada em qualquer ponto do texto (já normalizado), ou ''."""
    texto = re.sub(r"\bsjc\b", "sao jose dos campos", texto)
    for cidade in sorted(CIDADES_PROXIMAS | CIDADES_VERIFICAR_HORARIO, key=len, reverse=True):
        if re.search(r"\b" + cidade + r"\b", texto):
            return cidade.title()
    return ""


def descobrir_local(titulo, contexto):
    """
    Procura no título e no texto perto do link a cidade ou se é remoto. Devolve (modelo, cidade, estado).
    O contexto vem em pedaços separados por "|", ex.: "Tembici | São Paulo, São Paulo".
    """
    texto = normalizar(titulo + " " + contexto)
    if PALAVRAS_REMOTO.search(texto):
        return "remote", "", ""
    modelo = "hybrid" if PALAVRAS_HIBRIDO.search(texto) else "on-site"
    cidade = cidade_da_regiao(normalizar(titulo))  # ex.: "Programa de Estágio - TI - Lorena/SP"
    if cidade:
        return modelo, cidade, "São Paulo"
    for posicao, pedaco in enumerate(contexto.split("|")):
        # O 1º pedaço costuma ser a empresa: só vale como local se trouxer o estado junto.
        local = ler_local(pedaco, exige_estado=posicao == 0)
        if local:
            return modelo, *local
    cidade = cidade_da_regiao(texto)
    if cidade:
        return modelo, cidade, "São Paulo"
    achado = re.search(r"([a-z][a-z ]{2,30}),\s*([a-z]{2})\b", texto)
    if achado:
        return modelo, achado.group(1).strip().title(), achado.group(2).upper()
    return "", "", ""  # o e-mail não disse o local


PALAVRAS_DE_CARGO = re.compile(
    r"estagi|intern|trainee|analista|tecnico|assistente|auxiliar|desenvolv|engenheir|suporte|"
    r"seguranc|security|help ?desk|service ?desk|operador|especialista|developer|analyst|engineer|"
    r"\bjr\b|junior|pleno|senior|\bti\b"
)
# Pedaços do cartão que não são título nem empresa: nota da empresa, "6 dia(s)", salário, botões.
PEDACOS_DESCARTAVEIS = re.compile(
    r"^(\d[.,]\d\s*★?|★|\d+\s*(dia|hora|semana)|novo|new|r\$|candidat|easy apply|ver mais|promovid)",
)


def separar_cartao(texto_link):
    """
    Quando o link traz o cartão inteiro ("Spread 3.8 ★ | TÉCNICO DE ATENDIMENTO | Trabalho remoto | 6 dia(s)"),
    separa em (titulo, empresa, resto). Quando é só o título, devolve (texto, "", "").
    """
    partes = [p.strip() for p in texto_link.split("|")]
    partes = [re.sub(r"\s*\d[.,]\d\s*★\s*$", "", p).strip() for p in partes]  # tira a nota "3.8 ★"
    partes = [p for p in partes if p and not PEDACOS_DESCARTAVEIS.search(normalizar(p))]
    if len(partes) <= 1:
        return (partes[0] if partes else texto_link), "", ""
    posicao_titulo = next((i for i, p in enumerate(partes) if PALAVRAS_DE_CARGO.search(normalizar(p))), 0)
    titulo = partes[posicao_titulo]
    antes = partes[:posicao_titulo]
    depois = partes[posicao_titulo + 1:]
    empresa = antes[-1] if antes else (depois.pop(0) if depois else "")
    return titulo, empresa, " | ".join(depois)


def empresa_do_contexto(contexto):
    """O 1º pedaço do texto perto do link costuma ser a empresa; descarta se for local ou outro cargo."""
    primeiro = contexto.split("|")[0].strip()[:100]
    texto = normalizar(primeiro)
    if not texto or PALAVRAS_REMOTO.search(texto) or PALAVRAS_HIBRIDO.search(texto) \
            or re.search(r"presencial|on-?site", texto) or PALAVRAS_DE_CARGO.search(texto):
        return ""
    return primeiro


def vagas_do_email(mensagem, fonte):
    """Devolve a lista de vagas (dicionários no formato do Gupy) achadas num e-mail."""
    html, texto_puro = "", ""
    for parte in mensagem.walk():
        tipo = parte.get_content_type()
        if tipo not in ("text/html", "text/plain") or parte.get_filename():
            continue
        conteudo = parte.get_payload(decode=True) or b""
        conteudo = conteudo.decode(parte.get_content_charset() or "utf-8", errors="replace")
        if tipo == "text/html":
            html += conteudo
        else:
            texto_puro += conteudo

    leitor = LeitorDeLinks()
    if html:
        leitor.feed(html)
    else:
        # E-mail só em texto: transforma cada URL num "link" com a linha anterior como título.
        linhas = [l.strip() for l in texto_puro.splitlines()]
        for numero, linha in enumerate(linhas):
            for url in re.findall(r"https?://\S+", linha):
                titulo = linhas[numero - 1] if numero else ""
                leitor.pedacos.append(("link", url, titulo))
            leitor.pedacos.append(("texto", linha + " | "))

    vagas = {}
    for posicao, pedaco in enumerate(leitor.pedacos):
        if pedaco[0] != "link":
            continue
        href = desembrulhar_link(pedaco[1])
        if eh_link_temporario(href):
            # Link de "confirme seu e-mail" sem o endereço da vaga dentro: o token expira e não abre.
            continue
        titulo, empresa, resto_cartao = separar_cartao(pedaco[2])
        if not parece_link_de_vaga(fonte, href, titulo) or len(titulo) < 5:
            continue
        if empresa:
            # O cartão já trouxe empresa e local; o texto de fora do link é de outra coisa.
            contexto = " | ".join(p for p in (empresa, resto_cartao) if p)
        else:
            contexto = texto_depois(leitor.pedacos, posicao)
        id_vaga = id_da_vaga(fonte, href, titulo, contexto)
        if id_vaga in vagas:
            continue
        modelo, cidade, estado = descobrir_local(titulo, contexto)
        vagas[id_vaga] = {
            "id": id_vaga,
            "name": titulo,
            # Se o e-mail não disse a empresa, tenta pelo endereço da vaga (ex.: jobs.quickin.io/vocare/...).
            "careerPageName": empresa_do_contexto(contexto) or empresa_pelo_link(href) or None,
            "type": TIPO_ESTAGIO if PALAVRAS_ESTAGIO.search(normalizar(titulo + " " + contexto)) else "outro",
            "workplaceType": modelo,
            "city": cidade,
            "state": estado,
            "jobUrl": href,
            "description": contexto,
            "publishedDate": None,
            "applicationDeadline": None,
        }
    return list(vagas.values())


def avaliar_vaga_email(vaga):
    """Os mesmos filtros do Gupy, adaptados ao pouco que o e-mail informa. Devolve (aprovada, motivo)."""
    if vaga["type"] != TIPO_ESTAGIO:
        return False, "não é estágio"

    titulo = normalizar(vaga["name"])
    contexto = normalizar(vaga["description"])
    # No e-mail quase não há descrição; se o título já fala de TI/suporte/segurança, basta.
    titulo_fora_ti = any(re.search(p, titulo) for p in PALAVRAS_FORA_TI_TITULO)
    titulo_area = re.search(r"suporte|seguranc|infraestrutura|help ?desk|service ?desk", titulo)
    if not (eh_de_ti(titulo, contexto + " " + titulo) or (titulo_area and not titulo_fora_ti)):
        return False, "não parece ser de TI"

    modelo = vaga["workplaceType"]
    cidade = normalizar(vaga["city"])
    em_sp = normalizar(vaga["state"]) in ("sao paulo", "sp")  # existe Aparecida e Cruzeiro em outros estados
    if modelo == "remote":
        motivo = "remoto"
    elif em_sp and cidade in CIDADES_PROXIMAS:
        motivo = f"{modelo} em cidade próxima"
    elif em_sp and cidade in CIDADES_VERIFICAR_HORARIO:
        motivo = f"{modelo} em cidade mais longe (verificar horário)"
    elif not cidade:
        motivo = "local não informado no e-mail (conferir no link)"
    else:
        return False, f"local fora da área ({vaga['city']} - {vaga['state'] or '?'})"

    serve, motivo_req = avaliar_requisitos(titulo + " " + contexto)
    if not serve:
        return False, motivo_req
    return True, motivo


def consertar_vagas_antigas(conexao):
    """
    Conserta vagas de e-mail gravadas antes desta versão: troca o link de confirmação do Indeed
    (com token que expira) pelo link de verdade e preenche a empresa quando ficou vazia.
    Devolve quantas vagas mudaram.
    """
    with conexao.cursor() as cursor:
        cursor.execute("""
            SELECT id, url, empresa FROM vagas
            WHERE fonte NOT IN ('gupy', 'jooble', 'manual')
              AND (url ~* '[?&](next|url|redirect|apitoken|iauid)=' OR empresa IS NULL OR empresa = '')
        """)
        mudaram = 0
        for id_vaga, url, empresa in cursor.fetchall():
            novo_url = desembrulhar_link(url)
            nova_empresa = empresa or empresa_pelo_link(novo_url) or None
            if novo_url != url or nova_empresa != empresa:
                cursor.execute("UPDATE vagas SET url = %s, empresa = %s WHERE id = %s",
                               (novo_url, nova_empresa, id_vaga))
                mudaram += 1
    conexao.commit()
    return mudaram


# ---------------------------------------------------------------------------
# IMAP
# ---------------------------------------------------------------------------

def decodificar(cabecalho):
    try:
        return str(make_header(decode_header(cabecalho or "")))
    except Exception:
        return cabecalho or ""


def ler_emails(dias):
    """Entra na caixa e devolve a lista de e-mails (objetos email.message) dos últimos dias."""
    host = os.getenv("EMAIL_IMAP_HOST", "imap.gmail.com")
    usuario = os.getenv("EMAIL_USUARIO")
    senha = (os.getenv("EMAIL_SENHA_APP") or "").replace(" ", "")
    pasta = os.getenv("EMAIL_PASTA", "INBOX")
    if not usuario or not senha:
        print("Faltam EMAIL_USUARIO e EMAIL_SENHA_APP no .env (veja o README, parte 'Alertas por e-mail').")
        sys.exit(1)

    try:
        caixa = imaplib.IMAP4_SSL(host, timeout=30)
        caixa.login(usuario, senha)
    except imaplib.IMAP4.error as erro:
        print(f"O e-mail recusou o login: {erro}")
        print("Confira EMAIL_USUARIO e EMAIL_SENHA_APP. No Gmail precisa ser uma 'senha de app', não a senha normal.")
        sys.exit(1)
    except OSError as erro:
        print(f"Não consegui conectar em {host}: {erro}")
        sys.exit(1)

    status, _ = caixa.select(f'"{pasta}"', readonly=True)  # só leitura: não marca nada como lido
    if status != "OK":
        print(f"Não achei a pasta/marcador '{pasta}'. Confira EMAIL_PASTA no .env.")
        caixa.logout()
        sys.exit(1)
    print(f"Conectado ao e-mail {usuario} (pasta {pasta}, só leitura).")

    desde = (date.today() - timedelta(days=dias)).strftime("%d-%b-%Y")
    _, resultado = caixa.search(None, "SINCE", desde)
    numeros = resultado[0].split()

    mensagens = []
    for numero in numeros:
        _, dados = caixa.fetch(numero, "(BODY.PEEK[])")
        if dados and dados[0] and isinstance(dados[0], tuple):
            mensagens.append(email.message_from_bytes(dados[0][1]))
    caixa.logout()
    return mensagens


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    configurar_terminal()

    parser = argparse.ArgumentParser(description="Lê os e-mails de alerta de vagas e grava as vagas no banco")
    parser.add_argument("--dias", type=int, default=DIAS_PADRAO, help="quantos dias para trás olhar (padrão 7)")
    parser.add_argument("--diagnostico", action="store_true", help="mostra o que achou em cada e-mail, sem gravar")
    parser.add_argument("--salvar-html", action="store_true",
                        help="guarda os e-mails dos sites em logs/emails/ para ajustar a leitura")
    args = parser.parse_args()
    if args.salvar_html:
        args.diagnostico = True

    print("Coletor de alertas por e-mail iniciado.")
    mensagens = ler_emails(args.dias)
    print(f"E-mails dos últimos {args.dias} dias: {len(mensagens)}")

    conexao = None
    if not args.diagnostico:
        try:
            conexao = conectar_banco()
            print("Conectado ao banco de dados.")
            consertadas = consertar_vagas_antigas(conexao)
            if consertadas:
                print(f"Vagas antigas com link ou empresa consertados: {consertadas}")
        except Exception as erro:
            print(f"Não consegui conectar no banco: {erro}")
            sys.exit(1)

    novas_aprovadas = []
    total_vagas = 0
    ja_existiam = 0
    ignorados = 0
    de_candidatura = 0

    for mensagem in mensagens:
        remetente = decodificar(mensagem.get("From"))
        assunto = decodificar(mensagem.get("Subject"))
        fonte = identificar_fonte(remetente)
        if fonte is None:
            ignorados += 1
            if args.diagnostico:
                print(f"\n[ignorado] {remetente} | {assunto}  (remetente não é de site de vagas conhecido)")
            continue

        if eh_email_de_candidatura(remetente, assunto):
            de_candidatura += 1
            if args.diagnostico:
                print(f"\n[candidatura] {remetente} | {assunto}  (é sobre uma candidatura sua, não é vaga nova)")
            continue

        if args.salvar_html:
            # Guarda o e-mail inteiro em logs/emails/ (fora do GitHub) para ajustar a leitura de cada site.
            pasta = config.PASTA_LOGS / "emails"
            pasta.mkdir(parents=True, exist_ok=True)
            codigo = hashlib.sha1((mensagem.get("Message-ID") or assunto).encode("utf-8")).hexdigest()[:10]
            nome = f"{fonte['fonte']}_{codigo}.eml"
            (pasta / nome).write_bytes(mensagem.as_bytes())

        vagas = vagas_do_email(mensagem, fonte)
        total_vagas += len(vagas)
        if args.diagnostico:
            print(f"\n=== {fonte['nome']} | {assunto}")
            print(f"    de: {remetente} | vagas achadas: {len(vagas)}")

        for vaga in vagas:
            aprovada, motivo = avaliar_vaga_email(vaga)
            if args.diagnostico:
                marca = "OK " if aprovada else "-- "
                print(f"    {marca}{vaga['name'][:70]} | {vaga['careerPageName'] or '?'} | {motivo}")
                print(f"        id={vaga['id']}  contexto: {vaga['description'][:120]}")
                continue
            if motivo == "não é estágio":
                continue
            termo = f"e-mail {fonte['nome']}"
            if salvar_vaga(conexao, fonte["fonte"], vaga, termo, aprovada, motivo):
                if aprovada:
                    novas_aprovadas.append((fonte["nome"], vaga, motivo))
            else:
                ja_existiam += 1

    if conexao is not None:
        conexao.commit()
        conexao.close()

    if args.diagnostico:
        print(f"\nDiagnóstico: {total_vagas} vagas achadas, {ignorados} e-mails de outros remetentes. Nada foi gravado.")
        return

    print("\n" + "=" * 70)
    print(f"VAGAS NOVAS DOS E-MAILS QUE PASSARAM NOS FILTROS: {len(novas_aprovadas)}")
    print("=" * 70)
    for numero, (nome_fonte, vaga, motivo) in enumerate(novas_aprovadas, start=1):
        print(f"\n[{numero}] {vaga['name']}  ({nome_fonte})")
        print(f"    Empresa/local: {vaga['description'][:100]}")
        print(f"    Filtro: {motivo}")
        print(f"    Link: {vaga['jobUrl'][:150]}")

    print("\nResumo:")
    print(f"  Vagas achadas nos e-mails: {total_vagas}")
    print(f"  Já estavam no banco (ignoradas): {ja_existiam}")
    print(f"  E-mails sobre candidaturas suas (ignorados): {de_candidatura}")
    print(f"  E-mails de outros remetentes (ignorados): {ignorados}")


if __name__ == "__main__":
    main()
