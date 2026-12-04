"""
Vagas indicadas (registro manual).

Para vaga que chegou por fora do monitor (amigo mandou o link, você achou no celular...).
Você salva o texto da vaga num arquivo em dados/vagas_indicadas/ e este script grava no
mesmo banco, com origem "indicação (manual)". Depois a triagem dá a nota e, se passar de
NOTA_MINIMA_ALERTA, o Telegram avisa com currículo, carta e os botões 👍/👎, como as outras.

Formato do arquivo (texto simples; copie um dos que já estão na pasta):
    titulo: Intern, IT Site Support
    empresa: Danfoss
    link: https://br.indeed.com/viewjob?jk=9459534dec5d03a0
    cidade: Guaratinguetá
    estado: SP
    modelo: on-site            (remote, hybrid ou on-site)
    prazo: 2026-12-31          (opcional)
    indicada_por: amigo        (opcional, só para você lembrar)
    ---
    descrição completa da vaga (copie da página)...

Como rodar (a partir da pasta raiz do projeto):
    python -m app.coletores.manual dados/vagas_indicadas/danfoss_it_site_support.txt
    python -m app.coletores.manual dados/vagas_indicadas/*.txt     -> grava todas (as repetidas são ignoradas)
    python -m app.coletores.manual --teste dados/vagas_indicadas/x.txt -> só mostra a nota, sem gravar
"""

import argparse
import hashlib
import re
import sys
from pathlib import Path

from app.banco import conectar_ou_sair, salvar_vaga
from app.coletores.gupy import TIPO_ESTAGIO, avaliar_local
from app.triagem.triagem import triar_pendentes, triar_vaga
from app.util import configurar_terminal

FONTE = "manual"
CAMPOS_OBRIGATORIOS = ("titulo", "link")


def ler_arquivo(caminho):
    """Lê o arquivo da vaga. Devolve (campos, descricao)."""
    cabecalho, separador, descricao = Path(caminho).read_text(encoding="utf-8").partition("\n---\n")
    if not separador:
        raise ValueError("falta a linha '---' separando os dados da descrição")
    campos = {}
    for linha in cabecalho.splitlines():
        chave, _, valor = linha.partition(":")
        if chave.strip():
            campos[chave.strip().lower()] = valor.strip()
    faltando = [c for c in CAMPOS_OBRIGATORIOS if not campos.get(c)]
    if faltando:
        raise ValueError("faltam os campos: " + ", ".join(faltando))
    return campos, descricao.strip()


def id_da_vaga(link):
    """Usa o id do Indeed (jk=...) quando existe; senão, um código tirado do link."""
    achado = re.search(r"[?&]jk=([0-9a-f]+)", link)
    if achado:
        return "indeed-" + achado.group(1)
    return hashlib.sha1(link.encode("utf-8")).hexdigest()[:16]


def montar_vaga(campos, descricao):
    """Passa para o formato do Gupy, que o banco e a triagem já entendem."""
    return {
        "id": id_da_vaga(campos["link"]),
        "name": campos["titulo"],
        "careerPageName": campos.get("empresa") or None,
        "type": TIPO_ESTAGIO,
        "workplaceType": campos.get("modelo") or "on-site",
        "city": campos.get("cidade") or "",
        "state": campos.get("estado") or "",
        "jobUrl": campos["link"],
        "description": descricao,
        "publishedDate": None,
        "applicationDeadline": campos.get("prazo") or None,
    }


def main():
    configurar_terminal()
    parser = argparse.ArgumentParser(description="Grava no banco vagas indicadas (arquivo de texto)")
    parser.add_argument("arquivos", nargs="+", help="arquivos .txt em dados/vagas_indicadas/")
    parser.add_argument("--teste", action="store_true", help="só mostra a nota, sem gravar")
    args = parser.parse_args()

    vagas = []
    for caminho in args.arquivos:
        try:
            campos, descricao = ler_arquivo(caminho)
        except (OSError, ValueError) as erro:
            print(f"[pulado] {caminho}: {erro}")
            continue
        vaga = montar_vaga(campos, descricao)
        # Você escolheu a vaga, então ela entra mesmo fora dos filtros; o motivo só registra o local.
        _, motivo_local = avaliar_local(vaga)
        motivo = "indicação manual: " + motivo_local
        vagas.append((vaga, motivo, campos.get("indicada_por") or ""))

    if not vagas:
        sys.exit(1)

    if args.teste:
        for vaga, motivo, _ in vagas:
            nota, area, justificativa = triar_vaga(vaga["name"], vaga["description"], vaga["workplaceType"], motivo)
            print(f"nota {nota} | {area} | {vaga['name']} - {vaga['careerPageName']}\n  {justificativa}")
        print("\nTeste: nada foi gravado.")
        return

    conexao = conectar_ou_sair()
    novas = 0
    for vaga, motivo, indicada_por in vagas:
        termo = "indicação" + (f" ({indicada_por})" if indicada_por else "")
        if salvar_vaga(conexao, FONTE, vaga, termo, True, motivo):
            novas += 1
            print(f"Gravada: {vaga['name']} - {vaga['careerPageName']}")
        else:
            print(f"Já estava no banco: {vaga['name']} - {vaga['careerPageName']}")
    conexao.commit()

    triar_pendentes(conexao, refazer=False)
    with conexao.cursor() as cursor:
        cursor.execute(
            "SELECT id, nota, area, titulo, justificativa FROM vagas WHERE fonte = %s AND id_externo = ANY(%s)",
            (FONTE, [str(v["id"]) for v, _, _ in vagas]),
        )
        for id_vaga, nota, area, titulo, justificativa in cursor.fetchall():
            print(f"\n[id {id_vaga}] nota {nota} | {area} | {titulo}\n  {justificativa}")
    conexao.close()
    print(f"\n{novas} vaga(s) nova(s). Se a nota passar do mínimo, o próximo alerta do Telegram avisa com currículo e carta.")


if __name__ == "__main__":
    main()
