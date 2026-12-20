"""
Coletor do Jooble (versão 1), pela API oficial e gratuita.

O Jooble junta vagas de vários sites. A API é oficial: você pede uma chave grátis
em https://br.jooble.org/api/about e coloca no .env (JOOBLE_CHAVE). Nada de raspar o site.

O que ele faz, em ordem:
1. Faz poucas buscas (termos de estágio em suporte e segurança, perto de Guaratinguetá e remoto).
2. Aplica os mesmos filtros das outras fontes (estágio, TI, cidade ou remoto, formado/experiência).
3. Pula vagas que já vieram de outra fonte (o Jooble repete muitas vagas do Gupy).
4. Grava no mesmo banco, sem duplicar. Triagem e Telegram tratam igual às outras.

A chave tem limite de uso, então o coletor roda no máximo uma vez a cada
JOOBLE_INTERVALO_HORAS (padrão 20 h), mesmo que o monitor rode 4 vezes por dia.

Como rodar (a partir da pasta raiz do projeto):
    python -m app.coletores.jooble                 -> busca e grava no banco
    python -m app.coletores.jooble --diagnostico   -> mostra o que achou, sem gravar
    python -m app.coletores.jooble --forcar        -> ignora o intervalo de 20 h
"""

import argparse
import html
import os
import re
import sys
import time
from datetime import datetime, timedelta

import requests

from app import config
from app.banco import conectar_banco, existe_em_outra_fonte, salvar_vaga
from app.coletores.email_alertas import PALAVRAS_ESTAGIO, avaliar_vaga_email, descobrir_local
from app.coletores.gupy import TIPO_ESTAGIO
from app.util import configurar_terminal, normalizar

URL_API = "https://br.jooble.org/api/{chave}"
PAUSA_ENTRE_REQUISICOES = 2  # segundos
RESULTADOS_POR_PAGINA = 50
INTERVALO_PADRAO_HORAS = 20
ARQUIVO_ULTIMA_EXECUCAO = config.PASTA_LOGS / "jooble_ultima_execucao.txt"

# Cada busca gasta 1 requisição da chave. Poucas e boas.
# (termos, local, raio em km: o Jooble só aceita 0, 4, 8, 16, 26, 40 ou 80)
BUSCAS = [
    ("estágio suporte técnico, estágio TI, estágio help desk", "Guaratinguetá, SP", "80"),
    ("estágio segurança da informação, estágio cybersecurity, estágio infraestrutura", "Guaratinguetá, SP", "80"),
    # São José dos Campos fica fora do raio de 80 km de Guaratinguetá.
    ("estágio suporte técnico, estágio TI, estágio segurança da informação", "São José dos Campos, SP", "16"),
    ("estágio suporte técnico remoto, estágio TI home office", "Brasil", ""),
    ("estágio segurança da informação remoto, estágio SOC remoto", "Brasil", ""),
]


# ---------------------------------------------------------------------------
# Controle do intervalo
# ---------------------------------------------------------------------------

def pode_rodar_agora():
    horas = float(os.getenv("JOOBLE_INTERVALO_HORAS") or INTERVALO_PADRAO_HORAS)
    try:
        ultima = datetime.fromisoformat(ARQUIVO_ULTIMA_EXECUCAO.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return True, ""
    proxima = ultima + timedelta(hours=horas)
    if datetime.now() >= proxima:
        return True, ""
    return False, f"última busca em {ultima:%d/%m %H:%M}; a próxima só depois de {proxima:%d/%m %H:%M}"


def marcar_execucao():
    config.PASTA_LOGS.mkdir(exist_ok=True)
    ARQUIVO_ULTIMA_EXECUCAO.write_text(datetime.now().isoformat(timespec="minutes"), encoding="utf-8")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def buscar(chave, termos, local, raio):
    """Faz uma busca na API. Devolve a lista de vagas (dicionários do Jooble)."""
    corpo = {"keywords": termos, "location": local, "page": 1, "ResultOnPage": RESULTADOS_POR_PAGINA}
    if raio:
        corpo["radius"] = raio
    resposta = requests.post(URL_API.format(chave=chave), json=corpo, timeout=30)
    if resposta.status_code == 403:
        print("O Jooble recusou a chave (403). Confira JOOBLE_CHAVE no .env.")
        sys.exit(1)
    if resposta.status_code == 429:
        print("O Jooble disse que o limite da chave acabou (429). Tente de novo amanhã.")
        sys.exit(1)
    resposta.raise_for_status()
    return resposta.json().get("jobs") or []


def limpar(texto):
    """Tira as marcas de HTML que o Jooble manda no resumo (ex.: <b>estágio</b>)."""
    texto = html.unescape(re.sub(r"<[^>]+>", " ", texto or ""))
    return " ".join(texto.split())


def converter(item):
    """Passa a vaga do Jooble para o formato do Gupy, que os filtros e o banco já entendem."""
    titulo = limpar(item.get("title"))
    resumo = limpar(item.get("snippet"))
    local = limpar(item.get("location"))
    tipo_jooble = limpar(item.get("type"))
    if re.search(r"remot|home ?office|teletrabalho", normalizar(f"{titulo} {local} {resumo}")):
        modelo, cidade, estado = "remote", "", ""
    else:
        modelo, cidade, estado = descobrir_local(titulo, local)
    eh_estagio = PALAVRAS_ESTAGIO.search(normalizar(f"{titulo} {tipo_jooble}"))
    return {
        "id": str(item.get("id")),
        "name": titulo,
        "careerPageName": limpar(item.get("company")) or None,
        "type": TIPO_ESTAGIO if eh_estagio else "outro",
        "workplaceType": modelo,
        "city": cidade,
        "state": estado,
        "jobUrl": item.get("link") or "",
        "description": f"{local} | {resumo}",
        "publishedDate": item.get("updated") or None,
        "applicationDeadline": None,
    }


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def main():
    configurar_terminal()

    parser = argparse.ArgumentParser(description="Busca vagas de estágio no Jooble (API oficial)")
    parser.add_argument("--diagnostico", action="store_true", help="mostra o que achou, sem gravar")
    parser.add_argument("--forcar", action="store_true", help="ignora o intervalo mínimo entre buscas")
    args = parser.parse_args()

    print("Coletor do Jooble iniciado.")
    chave = (os.getenv("JOOBLE_CHAVE") or "").strip()
    if not chave:
        print("Falta JOOBLE_CHAVE no .env (veja o README, parte 'Jooble').")
        sys.exit(1)

    if not args.forcar and not args.diagnostico:
        pode, motivo = pode_rodar_agora()
        if not pode:
            print(f"Pulado para economizar a chave: {motivo}.")
            return

    vagas = {}
    for termos, local, raio in BUSCAS:
        try:
            itens = buscar(chave, termos, local, raio)
        except requests.RequestException as erro:
            print(f"Erro ao buscar '{termos}' em {local}: {erro}")
            continue
        print(f"Busca '{termos}' em {local}: {len(itens)} vagas")
        for item in itens:
            vaga = converter(item)
            vagas.setdefault(vaga["id"], (vaga, termos))
        time.sleep(PAUSA_ENTRE_REQUISICOES)
    if not args.diagnostico:
        marcar_execucao()

    conexao = None
    if not args.diagnostico:
        try:
            conexao = conectar_banco()
            print("Conectado ao banco de dados.")
        except Exception as erro:
            print(f"Não consegui conectar no banco: {erro}")
            sys.exit(1)

    novas_aprovadas = []
    ja_existiam = 0
    repetidas = 0
    for vaga, termos in vagas.values():
        aprovada, motivo = avaliar_vaga_email(vaga)
        if args.diagnostico:
            marca = "OK " if aprovada else "-- "
            print(f"  {marca}{vaga['name'][:60]} | {vaga['careerPageName'] or '?'} | {vaga['city'] or vaga['workplaceType'] or '?'} | {motivo}")
            continue
        if motivo == "não é estágio":
            continue
        if aprovada and existe_em_outra_fonte(conexao, "jooble", vaga["name"], vaga["careerPageName"]):
            aprovada, motivo = False, "repetida (já veio de outra fonte)"
            repetidas += 1
        if salvar_vaga(conexao, "jooble", vaga, f"jooble: {termos}", aprovada, motivo):
            if aprovada:
                novas_aprovadas.append((vaga, motivo))
        else:
            ja_existiam += 1

    if conexao is not None:
        conexao.commit()
        conexao.close()

    if args.diagnostico:
        print(f"\nDiagnóstico: {len(vagas)} vagas diferentes. Nada foi gravado.")
        return

    print("\n" + "=" * 70)
    print(f"VAGAS NOVAS DO JOOBLE QUE PASSARAM NOS FILTROS: {len(novas_aprovadas)}")
    print("=" * 70)
    for numero, (vaga, motivo) in enumerate(novas_aprovadas, start=1):
        print(f"\n[{numero}] {vaga['name']}")
        print(f"    Empresa:  {vaga['careerPageName'] or '?'}")
        print(f"    Filtro:   {motivo}")
        print(f"    Link:     {vaga['jobUrl']}")

    print("\nResumo:")
    print(f"  Vagas diferentes achadas: {len(vagas)}")
    print(f"  Já estavam no banco (ignoradas): {ja_existiam}")
    print(f"  Repetidas de outra fonte: {repetidas}")


if __name__ == "__main__":
    main()
