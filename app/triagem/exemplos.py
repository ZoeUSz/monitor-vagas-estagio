"""
Confere a triagem com vagas de exemplo (sem banco, sem internet).

Cada arquivo em dados/exemplos_triagem/ é uma vaga real que você já avaliou à mão,
com a faixa de nota que ela deveria ter ("esperado: 8-10"). Depois de mexer no perfil.py
ou nas regras da triagem, rode isto para ver se as notas continuam fazendo sentido:

    python -m app.triagem.exemplos

Formato do arquivo (texto simples):
    titulo: Estágio em TI
    empresa: Nome da empresa
    modelo: on-site            (remote, hybrid ou on-site)
    motivo: on-site em cidade próxima   (o mesmo texto que o coletor grava)
    esperado: 4-6.5
    ---
    descrição completa da vaga...
"""

import sys

from app.config import RAIZ
from app.triagem.triagem import triar_vaga
from app.util import configurar_terminal

PASTA_EXEMPLOS = RAIZ / "dados" / "exemplos_triagem"


def ler_exemplo(caminho):
    cabecalho, _, descricao = caminho.read_text(encoding="utf-8").partition("\n---\n")
    campos = {}
    for linha in cabecalho.splitlines():
        chave, _, valor = linha.partition(":")
        campos[chave.strip()] = valor.strip()
    minimo, _, maximo = campos.get("esperado", "0-10").partition("-")
    return campos, descricao.strip(), float(minimo), float(maximo or 10)


def main():
    configurar_terminal()
    arquivos = sorted(PASTA_EXEMPLOS.glob("*.txt"))
    if not arquivos:
        print(f"Nenhum exemplo em {PASTA_EXEMPLOS}")
        return
    fora = 0
    for caminho in arquivos:
        campos, descricao, minimo, maximo = ler_exemplo(caminho)
        nota, area, justificativa = triar_vaga(campos.get("titulo", ""), descricao,
                                               campos.get("modelo"), campos.get("motivo"))
        ok = minimo <= nota <= maximo
        fora += not ok
        print(f"{'OK  ' if ok else 'FORA'} nota {nota:>4} (esperado {minimo:g} a {maximo:g}) | {area:<13} | "
              f"{campos.get('titulo')} - {campos.get('empresa')}")
        print(f"     {justificativa}")
    print(f"\n{len(arquivos) - fora} de {len(arquivos)} exemplos dentro da faixa esperada.")
    sys.exit(1 if fora else 0)


if __name__ == "__main__":
    main()
