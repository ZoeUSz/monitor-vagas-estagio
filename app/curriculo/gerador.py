"""
Gerador de currículo adaptado e carta de apresentação (versão 1, regras locais).

O que ele faz, em ordem:
1. Lê os seus dados do arquivo dados/curriculo.json (fica fora do GitHub).
2. Pega a vaga no banco e escolhe a versão do currículo pela área que a triagem marcou:
   suporte ou cybersecurity (vaga "misto" usa cybersecurity se o título falar de segurança).
3. Monta a carta de apresentação com o nome da empresa, da vaga, as habilidades
   que a vaga pede e você tem, e a frase de local (cidade próxima ou remoto).
4. Salva currículo e carta em Word (.docx, para revisar) e PDF (para anexar),
   numa pasta por vaga dentro de saida/.

Nada é enviado para empresa nenhuma: você sempre revisa e envia.

Como rodar (a partir da pasta raiz do projeto):
    python -m app.curriculo.gerador --listar            -> mostra as vagas e o número (id) de cada uma
    python -m app.curriculo.gerador --vaga 12           -> gera currículo e carta da vaga 12
    python -m app.curriculo.gerador --melhores          -> gera para as vagas com nota boa que ainda não têm arquivos
    python -m app.curriculo.gerador --area suporte      -> só o currículo de uma área, sem vaga (suporte ou cybersecurity)
    python -m app.curriculo.gerador --generica suporte  -> carta que serve para qualquer vaga da área
"""

import argparse
import html
import json
import os
import re
import sys
from datetime import date, datetime

from app import config
from app.banco import conectar_ou_sair
from app.triagem.triagem import pontuar_habilidades
from app.util import configurar_terminal, normalizar

ARQUIVO_DADOS = config.RAIZ / "dados" / "curriculo.json"
PASTA_SAIDA = config.RAIZ / "saida"
AREAS = ("suporte", "cybersecurity")
NOMES_DAS_AREAS = {"suporte": "suporte técnico e infraestrutura de TI", "cybersecurity": "segurança da informação"}

# Habilidades da triagem que não fazem sentido citar na carta.
HABILIDADES_FORA_DA_CARTA = {"inglês"}
MAXIMO_HABILIDADES_NA_CARTA = 4

# O campo "Apresente-se" da Gupy aceita até 1.500 caracteres de texto simples.
LIMITE_APRESENTACAO = 1500
# Frase padrão do GitHub, se o curriculo.json não tiver "portfolio" na carta.
PORTFOLIO_PADRAO = "Meus projetos e o código deles estão no meu GitHub: {github}."


# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------

def carregar_dados():
    if not ARQUIVO_DADOS.exists():
        print(f"Não achei {ARQUIVO_DADOS}.")
        print("Copie dados/curriculo.example.json para dados/curriculo.json e preencha com os seus dados.")
        sys.exit(1)
    with open(ARQUIVO_DADOS, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def escolher_area(area_triagem, titulo):
    """Converte a área da triagem em uma das duas versões do currículo."""
    if area_triagem in AREAS:
        return area_triagem
    if re.search(r"seguranca|cyber|\bsoc\b|pentest|infosec", normalizar(titulo)):
        return "cybersecurity"
    return "suporte"


def nome_de_arquivo(texto):
    """'Vagas Valgroup!' -> 'Vagas_Valgroup' (sem acento e sem símbolo, para nome de arquivo)."""
    texto = normalizar(texto).title()
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto[:40] or "vaga"


def juntar_lista(itens):
    """['a', 'b', 'c'] -> 'a, b e c'."""
    if len(itens) <= 1:
        return "".join(itens)
    return ", ".join(itens[:-1]) + " e " + itens[-1]


# ---------------------------------------------------------------------------
# Conteúdo (o mesmo conteúdo vira Word e PDF)
# ---------------------------------------------------------------------------
# Cada bloco é uma tupla (tipo, texto). Tipos: nome, subtitulo, contato, secao, paragrafo, item.

def montar_curriculo(dados, area):
    versao = dados["versoes"][area]
    formacao = dados["formacao"]

    contato = " | ".join(x for x in [
        dados.get("cidade"), dados.get("telefone"), dados.get("email"),
        dados.get("linkedin"), dados.get("github"),
    ] if x)

    blocos = [
        ("nome", dados["nome"]),
        ("subtitulo", dados.get("titulo", "")),
        ("contato", contato),
        ("secao", "Resumo"),
        ("paragrafo", versao["resumo"]),
        ("secao", "Conhecimentos Técnicos"),
    ]
    blocos += [("item", h) for h in versao["habilidades"]]

    blocos.append(("secao", "Experiência Prática"))
    blocos += [("item", e) for e in dados.get("experiencia", [])]

    blocos.append(("secao", "Formação"))
    blocos.append(("paragrafo", f"{formacao['curso']}, {formacao['instituicao']}, {formacao['periodo']}"))
    blocos.append(("paragrafo", formacao["situacao"]))
    if formacao.get("tcc"):
        blocos.append(("paragrafo", f"TCC: {formacao['tcc']}"))

    # Na versão de cybersecurity, as certificações vêm antes (são o ponto forte).
    certificacoes = [("secao", "Certificações")] + [("item", c) for c in dados.get("certificacoes", [])]
    if area == "cybersecurity":
        posicao = blocos.index(("secao", "Experiência Prática"))
        blocos[posicao:posicao] = certificacoes
    else:
        blocos += certificacoes

    blocos.append(("secao", "Idiomas"))
    blocos += [("item", i) for i in dados.get("idiomas", [])]
    return blocos


def limpar_empresa(nome):
    """'Vagas Valgroup' -> 'Valgroup' (o Gupy mostra o nome da página de carreiras, não da empresa)."""
    nome = (nome or "").strip()
    nome = re.sub(r"^(vagas|carreiras?|trabalhe conosco|oportunidades( de estágio)?|programa de estágio)\s*[|:-]?\s*",
                  "", nome, flags=re.IGNORECASE)
    return nome.strip(" |-") or "empresa"


def limpar_titulo(titulo):
    """'Programa de Estágio - TI - Lorena/SP' -> 'Programa de Estágio - TI' (tira a cidade do fim)."""
    titulo = (titulo or "estágio").strip()
    return re.sub(r"\s*[-|]\s*[^-|]+/\s*[A-Za-z]{2}\s*$", "", titulo).strip() or titulo


def frase_portfolio(dados):
    """Frase com o link do GitHub (a Gupy não tem campo para ele no currículo)."""
    if not dados.get("github"):
        return ""
    return dados["carta"].get("portfolio", PORTFOLIO_PADRAO).format(github=dados["github"])


def montar_carta(dados, area, vaga):
    """Carta para uma vaga, em blocos para Word e PDF."""
    saudacao, paragrafos = conteudo_carta(dados, area, vaga)
    return finalizar_carta(dados, saudacao, paragrafos)


def conteudo_carta(dados, area, vaga):
    """Saudação e parágrafos da carta: cita o nome da vaga e as habilidades que ela pede, sem depender da empresa."""
    modelo = dados["carta"]
    empresa = limpar_empresa(vaga["empresa"])
    titulo = limpar_titulo(vaga["titulo"])

    descricao = normalizar(vaga["titulo"]) + " " + normalizar(html.unescape(vaga["descricao"] or ""))
    _, habilidades = pontuar_habilidades(descricao)
    habilidades = [
        h for h in habilidades
        if h not in HABILIDADES_FORA_DA_CARTA and not h.startswith("seu curso")
    ][:MAXIMO_HABILIDADES_NA_CARTA]

    paragrafos = [modelo["abertura"].format(vaga=titulo, empresa=empresa)]
    paragrafos.append(dados["versoes"][area]["carta_area"])
    if habilidades:
        paragrafos.append(modelo["habilidades"].format(habilidades=juntar_lista(habilidades)))
    if modelo.get("projetos"):
        paragrafos.append(modelo["projetos"])
    if frase_portfolio(dados):
        paragrafos.append(frase_portfolio(dados))

    if vaga["modelo_trabalho"] == "remote":
        paragrafos.append(modelo["local_remoto"])
    elif vaga["cidade"]:
        paragrafos.append(modelo["local_proximo"].format(cidade=vaga["cidade"]))

    paragrafos.append(modelo["fechamento"])
    return modelo["saudacao"].format(empresa=empresa, vaga=titulo), paragrafos


def montar_carta_generica(dados, area):
    """Carta que serve para qualquer vaga da área, em blocos para Word e PDF."""
    saudacao, paragrafos = conteudo_carta_generica(dados, area)
    return finalizar_carta(dados, saudacao, paragrafos)


def conteudo_carta_generica(dados, area):
    """Carta que serve para qualquer vaga da área (para colar no Indeed, LinkedIn, CIEE...)."""
    modelo = dados["carta"]
    paragrafos = [
        modelo.get("abertura_generica", modelo["abertura"]).format(area=NOMES_DAS_AREAS[area], vaga="", empresa=""),
        dados["versoes"][area]["carta_area"],
    ]
    if modelo.get("projetos"):
        paragrafos.append(modelo["projetos"])
    if frase_portfolio(dados):
        paragrafos.append(frase_portfolio(dados))
    if modelo.get("local_generico"):
        paragrafos.append(modelo["local_generico"])
    paragrafos.append(modelo["fechamento"])
    return modelo["saudacao"].format(empresa="", vaga=""), paragrafos


def texto_apresentacao(dados, paragrafos):
    """
    Versão curta da carta, em texto simples, para colar no campo "Apresente-se" da Gupy
    (até 1.500 caracteres). Sem saudação e sem assinatura. Se passar do limite, tira
    primeiro as frases menos importantes (local, habilidades, fechamento).
    """
    modelo = dados["carta"]
    texto = lambda ps: "\n\n".join(p for p in ps if p)
    paragrafos = list(paragrafos)
    descartaveis = [modelo.get(c) for c in ("local_proximo", "local_remoto", "local_generico", "habilidades", "fechamento")]
    for paragrafo in reversed(paragrafos[:]):
        if len(texto(paragrafos)) <= LIMITE_APRESENTACAO:
            break
        if any(d and paragrafo.startswith(d.split("{")[0]) for d in descartaveis):
            paragrafos.remove(paragrafo)
    resultado = texto(paragrafos)
    if len(resultado) > LIMITE_APRESENTACAO:
        # Último recurso: corta no fim da última frase que cabe.
        corte = resultado[:LIMITE_APRESENTACAO]
        resultado = corte[:corte.rfind(".") + 1] or corte
    return resultado


def finalizar_carta(dados, saudacao, paragrafos):
    """Põe a saudação em cima e a assinatura com contato embaixo (sem cidade e data, como em carta enviada por site)."""
    modelo = dados["carta"]
    blocos = [("paragrafo", saudacao)]
    blocos += [("paragrafo", p) for p in paragrafos]
    blocos += [
        ("paragrafo", ""),
        ("paragrafo", modelo["assinatura"]),
        ("paragrafo", dados["nome"]),
        ("paragrafo", " | ".join(x for x in [dados.get("telefone"), dados.get("email")] if x)),
        ("paragrafo", " | ".join(x for x in [dados.get("linkedin"), dados.get("github")] if x)),
    ]
    return blocos


# ---------------------------------------------------------------------------
# Word (.docx)
# ---------------------------------------------------------------------------

def salvar_docx(blocos, caminho):
    from docx import Document
    from docx.shared import Cm, Pt, RGBColor

    azul = RGBColor(0x1F, 0x3A, 0x5F)
    documento = Document()
    for secao in documento.sections:
        secao.top_margin = secao.bottom_margin = Cm(1.8)
        secao.left_margin = secao.right_margin = Cm(2)

    estilo = documento.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(10.5)

    for tipo, texto in blocos:
        if tipo == "item":
            paragrafo = documento.add_paragraph(texto, style="List Bullet")
        else:
            paragrafo = documento.add_paragraph()
            run = paragrafo.add_run(texto)
            if tipo == "nome":
                run.bold = True
                run.font.size = Pt(18)
                run.font.color.rgb = azul
            elif tipo == "subtitulo":
                run.font.size = Pt(11)
            elif tipo == "contato":
                run.font.size = Pt(9)
            elif tipo == "secao":
                run.bold = True
                run.font.size = Pt(12)
                run.font.color.rgb = azul
                paragrafo.paragraph_format.space_before = Pt(10)
        paragrafo.paragraph_format.space_after = Pt(3)

    documento.save(caminho)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def texto_pdf(texto):
    """A fonte padrão do PDF só tem os caracteres do português (latin-1); troca o resto."""
    trocas = {"–": "-", "—": "-", "•": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."}
    for de, para in trocas.items():
        texto = texto.replace(de, para)
    return texto.encode("latin-1", "replace").decode("latin-1")


def salvar_pdf(blocos, caminho):
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_margins(20, 18, 20)
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    largura = pdf.w - pdf.l_margin - pdf.r_margin

    for tipo, texto in blocos:
        texto = texto_pdf(texto)
        pdf.set_text_color(0, 0, 0)
        if tipo == "nome":
            pdf.set_font("Helvetica", "B", 18)
            pdf.set_text_color(0x1F, 0x3A, 0x5F)
            pdf.multi_cell(largura, 9, texto, align="L", new_x="LMARGIN", new_y="NEXT")
        elif tipo == "subtitulo":
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(largura, 6, texto, align="L", new_x="LMARGIN", new_y="NEXT")
        elif tipo == "contato":
            pdf.set_font("Helvetica", "", 8.5)
            pdf.multi_cell(largura, 5, texto, align="L", new_x="LMARGIN", new_y="NEXT")
        elif tipo == "secao":
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_text_color(0x1F, 0x3A, 0x5F)
            pdf.multi_cell(largura, 7, texto, align="L", new_x="LMARGIN", new_y="NEXT")
            y = pdf.get_y()
            pdf.set_draw_color(0x1F, 0x3A, 0x5F)
            pdf.line(pdf.l_margin, y, pdf.l_margin + largura, y)
            pdf.ln(1.5)
        elif tipo == "item":
            pdf.set_font("Helvetica", "", 10)
            pdf.set_x(pdf.l_margin + 3)
            pdf.multi_cell(largura - 3, 5.2, "- " + texto, align="L", new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.set_font("Helvetica", "", 10.5)
            if texto:
                pdf.multi_cell(largura, 5.5, texto, align="L", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)

    pdf.output(str(caminho))


# ---------------------------------------------------------------------------
# Geração por vaga
# ---------------------------------------------------------------------------

def buscar_vaga(conexao, id_vaga):
    sql = """
        SELECT id, titulo, empresa, area, descricao, modelo_trabalho, cidade, nota
        FROM vagas WHERE id = %s
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (id_vaga,))
        linha = cursor.fetchone()
    if not linha:
        return None
    campos = ["id", "titulo", "empresa", "area", "descricao", "modelo_trabalho", "cidade", "nota"]
    return dict(zip(campos, linha))


def gerar_para_vaga(conexao, dados, id_vaga):
    """Gera currículo e carta (Word e PDF) de uma vaga. Devolve a lista de arquivos criados."""
    vaga = buscar_vaga(conexao, id_vaga)
    if vaga is None:
        raise ValueError(f"não existe vaga com id {id_vaga}")

    area = escolher_area(vaga["area"], vaga["titulo"])
    pasta = PASTA_SAIDA / f"{date.today():%Y-%m-%d}_{nome_de_arquivo(vaga['empresa'] or '')}_{vaga['id']}"
    pasta.mkdir(parents=True, exist_ok=True)

    nome = nome_de_arquivo(dados["nome"])
    curriculo = montar_curriculo(dados, area)
    saudacao, paragrafos = conteudo_carta(dados, area, vaga)
    carta = finalizar_carta(dados, saudacao, paragrafos)

    arquivos = []
    for blocos, base in ((curriculo, f"Curriculo_{nome}"), (carta, f"Carta_{nome}")):
        salvar_docx(blocos, pasta / f"{base}.docx")
        salvar_pdf(blocos, pasta / f"{base}.pdf")
        arquivos += [pasta / f"{base}.docx", pasta / f"{base}.pdf"]

    # Texto curto para o campo "Apresente-se" da Gupy (não entra na lista de anexos).
    (pasta / "Apresentacao_Gupy.txt").write_text(texto_apresentacao(dados, paragrafos) + "\n", encoding="utf-8")

    with conexao.cursor() as cursor:
        cursor.execute("UPDATE vagas SET documentos_em = now() WHERE id = %s", (id_vaga,))
    conexao.commit()

    print(f"\nVaga {vaga['id']}: {vaga['titulo'].strip()} ({vaga['empresa']})")
    print(f"  Versão do currículo: {area}")
    print(f"  Pasta: {pasta}")
    return arquivos


def listar_vagas(conexao):
    sql = """
        SELECT id, nota, area, titulo, empresa, documentos_em
        FROM vagas WHERE aprovada AND nota IS NOT NULL
        ORDER BY nota DESC
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql)
        linhas = cursor.fetchall()
    print(f"\n{'id':>5}  {'nota':>4}  {'área':<13}  vaga")
    for id_vaga, nota, area, titulo, empresa, documentos_em in linhas:
        marca = "  (já gerado)" if documentos_em else ""
        print(f"{id_vaga:>5}  {nota:>4}  {area or '-':<13}  {titulo.strip()} - {empresa}{marca}")


def ids_das_melhores(conexao, nota_minima):
    sql = """
        SELECT id FROM vagas
        WHERE aprovada AND nota >= %s AND documentos_em IS NULL
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= %s)
        ORDER BY nota DESC
    """
    with conexao.cursor() as cursor:
        cursor.execute(sql, (nota_minima, date.today()))
        return [linha[0] for linha in cursor.fetchall()]


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    configurar_terminal()

    parser = argparse.ArgumentParser(description="Gera currículo adaptado e carta de apresentação")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--listar", action="store_true", help="mostra as vagas com nota e o id de cada uma")
    grupo.add_argument("--vaga", type=int, help="id da vaga (veja com --listar)")
    grupo.add_argument("--melhores", action="store_true", help="gera para as vagas com nota boa ainda sem arquivos")
    grupo.add_argument("--area", choices=AREAS, help="gera só o currículo de uma área, sem vaga")
    grupo.add_argument("--generica", choices=AREAS, help="gera uma carta que serve para qualquer vaga da área")
    args = parser.parse_args()

    dados = carregar_dados()

    if args.generica:
        PASTA_SAIDA.mkdir(exist_ok=True)
        base = PASTA_SAIDA / f"Carta_{nome_de_arquivo(dados['nome'])}_generica_{args.generica}"
        saudacao, paragrafos = conteudo_carta_generica(dados, args.generica)
        blocos = finalizar_carta(dados, saudacao, paragrafos)
        salvar_docx(blocos, base.with_suffix(".docx"))
        salvar_pdf(blocos, base.with_suffix(".pdf"))
        curto = texto_apresentacao(dados, paragrafos)
        base.with_suffix(".txt").write_text(curto + "\n", encoding="utf-8")
        print(f"Carta genérica de {args.generica} salva em: {base}.docx, .pdf e .txt")
        print(f"\nTexto para o campo \"Apresente-se\" da Gupy ({len(curto)} de {LIMITE_APRESENTACAO} caracteres):\n")
        print(curto)
        return

    if args.area:
        PASTA_SAIDA.mkdir(exist_ok=True)
        base = PASTA_SAIDA / f"Curriculo_{nome_de_arquivo(dados['nome'])}_{args.area}"
        blocos = montar_curriculo(dados, args.area)
        salvar_docx(blocos, base.with_suffix(".docx"))
        salvar_pdf(blocos, base.with_suffix(".pdf"))
        print(f"Currículo de {args.area} salvo em: {base}.docx e .pdf")
        return

    conexao = conectar_ou_sair()

    if args.listar:
        listar_vagas(conexao)
    elif args.vaga:
        try:
            gerar_para_vaga(conexao, dados, args.vaga)
        except ValueError as erro:
            print(f"Erro: {erro}. Veja os ids com: python -m app.curriculo.gerador --listar")
            sys.exit(1)
    else:
        nota_minima = float(os.getenv("NOTA_MINIMA_ALERTA") or 7)
        ids = ids_das_melhores(conexao, nota_minima)
        print(f"Vagas com nota {nota_minima} ou mais sem currículo gerado: {len(ids)}")
        for id_vaga in ids:
            gerar_para_vaga(conexao, dados, id_vaga)

    conexao.close()
    print("\nRevise os arquivos antes de enviar. O .docx é para editar; o .pdf é para anexar.")
    print(f"Gerado em {datetime.now():%d/%m/%Y %H:%M}.")


if __name__ == "__main__":
    main()
