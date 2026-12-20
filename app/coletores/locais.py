"""
Reconhece cidades brasileiras no texto curto que vem nos alertas ("Campinas, São Paulo", "Santos - SP").

A lista de cidades (municipios.txt, uma por linha: "Nome;UF") é a lista oficial do IBGE.
"""

import re
from pathlib import Path

from app.util import normalizar

ARQUIVO_MUNICIPIOS = Path(__file__).with_name("municipios.txt")

ESTADOS = {
    "AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MG": "Minas Gerais",
    "MS": "Mato Grosso do Sul", "MT": "Mato Grosso", "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco",
    "PI": "Piauí", "PR": "Paraná", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RO": "Rondônia",
    "RR": "Roraima", "RS": "Rio Grande do Sul", "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
    "TO": "Tocantins",
}
# Aceita a sigla e o nome por extenso: "sp" e "sao paulo" -> "SP".
UF_POR_NOME = {normalizar(nome): uf for uf, nome in ESTADOS.items()} | {uf.lower(): uf for uf in ESTADOS}


def _carregar_municipios():
    """{nome sem acento: {UF: nome oficial}}. O mesmo nome pode existir em vários estados."""
    municipios = {}
    for linha in ARQUIVO_MUNICIPIOS.read_text(encoding="utf-8").splitlines():
        nome, _, uf = linha.partition(";")
        if uf:
            municipios.setdefault(normalizar(nome), {})[uf] = nome
    return municipios


MUNICIPIOS = _carregar_municipios()


def ler_local(pedaco, exige_estado=False):
    """
    Lê um pedaço que é SÓ o local e devolve (cidade, estado por extenso), ou None se não for um local.
    exige_estado=True recusa cidade sozinha, para não confundir com o nome de uma empresa.
    Cidade sozinha que existe em vários estados: vale a de São Paulo, se houver; senão o estado fica vazio.
    """
    texto = " ".join(normalizar(pedaco).split())
    achado = re.fullmatch(r"(.+?)\s*(?:,|/|\s-)\s*([a-z ]+)", texto)
    if achado and achado.group(2) in UF_POR_NOME:
        uf = UF_POR_NOME[achado.group(2)]
        nome = MUNICIPIOS.get(achado.group(1), {}).get(uf)
        return (nome, ESTADOS[uf]) if nome else None
    if exige_estado or texto not in MUNICIPIOS:
        return None
    ufs = MUNICIPIOS[texto]
    uf = "SP" if "SP" in ufs else (next(iter(ufs)) if len(ufs) == 1 else "")
    return ufs.get(uf) or next(iter(ufs.values())), ESTADOS.get(uf, "")
