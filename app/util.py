"""Funções pequenas usadas por vários scripts."""

import re
import sys
import unicodedata
from urllib.parse import parse_qs, unquote, urlparse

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


# ---------------------------------------------------------------------------
# De onde veio a vaga
# ---------------------------------------------------------------------------

# Nome bonito de cada fonte gravada no banco (coluna "fonte").
NOMES_DAS_FONTES = {
    "gupy": "Gupy (site)",
    "jooble": "Jooble (API)",
    "linkedin": "e-mail do LinkedIn",
    "indeed": "e-mail do Indeed",
    "glassdoor": "e-mail do Glassdoor",
    "vagas": "e-mail do Vagas.com",
    "catho": "e-mail da Catho",
    "infojobs": "e-mail da InfoJobs",
    "nube": "e-mail do Nube",
    "ciadeestagios": "e-mail da Cia de Estágios",
    "jobbol": "e-mail do Jobbol",
    "ciee": "e-mail do CIEE",
    "ciadetalentos": "e-mail da Cia de Talentos",
    "manual": "indicação (manual)",
}


def nome_da_origem(fonte):
    """'indeed' -> 'e-mail do Indeed', 'jooble' -> 'Jooble (API)'. Fonte desconhecida: devolve como veio."""
    if not fonte:
        return "?"
    return NOMES_DAS_FONTES.get(fonte, fonte)


# ---------------------------------------------------------------------------
# Links das vagas
# ---------------------------------------------------------------------------

# Parâmetros onde os sites escondem o link de verdade
# (ex.: Indeed manda apply.indeed.com/.../confirmemail?...&next=https%3A%2F%2Fjobs.quickin.io%2F...).
CHAVES_DE_DESTINO = ("next", "url", "u", "target", "redirect", "redirect_url", "redirectUrl",
                     "return_url", "returnUrl", "continue", "dest", "destination")

# Link que só serve para confirmar e-mail / entrar na conta. Tem token que expira, então não abre depois.
LINK_TEMPORARIO = re.compile(r"confirm-?e?mail|confirmemail|verify|verificar|/login|/signin|magic-?link", re.I)
# Parâmetros com token ou rastreio pessoal: tiramos do link final.
PARAMETROS_DE_TOKEN = re.compile(r"^(api_?token|token|ia_?uid|auth|session|sid|signature|sig)$", re.I)


def desembrulhar_link(href):
    """Tira o link verdadeiro de dentro de links de redirecionamento ou confirmação de e-mail."""
    from html import unescape

    href = unescape(href or "").strip()
    for _ in range(3):
        consulta = parse_qs(urlparse(href).query)
        for chave in CHAVES_DE_DESTINO:
            valor = unquote(consulta.get(chave, [""])[0])
            if valor.startswith("http"):
                href = valor
                break
        else:
            break
    return limpar_tokens(href)


def limpar_tokens(href):
    """Remove do link parâmetros de token (apiToken, iaUid...), que expiram ou identificam você."""
    partes = urlparse(href)
    if not partes.query:
        return href
    pares = [p for p in partes.query.split("&") if p and not PARAMETROS_DE_TOKEN.match(p.split("=")[0])]
    return partes._replace(query="&".join(pares)).geturl()


def eh_link_temporario(href):
    """True se o link (já desembrulhado) ainda é de confirmação/login, que expira e não mostra a vaga."""
    return bool(LINK_TEMPORARIO.search(urlparse(href).path or ""))


# Sites de recrutamento que põem o nome da empresa no endereço da vaga.
# O grupo entre parênteses é o "apelido" da empresa.
EMPRESA_NO_LINK = [
    r"jobs\.quickin\.io/([^/?#]+)",
    r"^https?://([^./]+)\.gupy\.io",
    r"jobs\.lever\.co/([^/?#]+)",
    r"boards(?:\.eu)?\.greenhouse\.io/([^/?#]+)",
    r"job-boards\.greenhouse\.io/([^/?#]+)",
    r"^https?://([^./]+)\.recruitee\.com",
    r"^https?://([^./]+)\.inhire\.app",
    r"jobs\.kenoby\.com/([^/?#]+)",
    r"^https?://([^./]+)\.breezy\.hr",
    r"apply\.workable\.com/([^/?#]+)",
    r"jobs\.smartrecruiters\.com/([^/?#]+)",
    r"^https?://([^./]+)\.bamboohr\.com",
    r"^https?://(?:www\.)?([^./]+)\.(?:pinpointhq|teamtailor)\.com",
]
APELIDOS_QUE_NAO_SAO_EMPRESA = {"www", "jobs", "portal", "vagas", "careers", "carreiras", "app", "apply"}


def empresa_pelo_link(href):
    """
    Quando o e-mail não traz a empresa, tenta descobrir pelo endereço da vaga.
    Ex.: jobs.quickin.io/vocare/jobs/... -> 'Vocare'. Devolve '' se não der.
    """
    for padrao in EMPRESA_NO_LINK:
        achado = re.search(padrao, href or "", re.I)
        if achado:
            apelido = unquote(achado.group(1)).lower()
            if apelido in APELIDOS_QUE_NAO_SAO_EMPRESA:
                continue
            return re.sub(r"[-_]+", " ", apelido).strip().title()
    return ""
