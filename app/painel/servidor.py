"""
Escritório 2D dos agentes: um servidor web bem pequeno (só a biblioteca padrão do Python).

Mostra uma página (app/painel/index.html) onde cada parte do monitor é um bonequinho:
quem está trabalhando vai para a sua sala e senta no computador; quem está parado passeia
na área de descanso. Embaixo, contagens e as últimas vagas boas.

Endereços:
    /            -> a página do escritório
    /api/estado  -> os dados em JSON (a página pergunta a cada 3 segundos)
    /?demo=1     -> modo demonstração: os bonecos trabalham sozinhos, sem olhar o banco

Como rodar (a partir da pasta raiz do projeto):
    python -m app.painel.servidor
e abra http://127.0.0.1:8080 no navegador.

Segurança: por padrão só aceita conexão da própria máquina (127.0.0.1). No servidor,
acesse pelo túnel SSH (veja o README). Se um dia abrir a porta, defina PAINEL_SENHA no .env.
"""

import base64
import hmac
import json
import os
import time
from datetime import date, datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import config  # noqa: F401  (carrega o .env)
from app.banco import conectar_banco
from app.status import AGENTES

PASTA = Path(__file__).resolve().parent
PAGINA = PASTA / "index.html"
SEGUNDOS_DE_CACHE = 2  # várias abas abertas não multiplicam as consultas ao banco

_cache = {"quando": 0.0, "dados": None}
_conexao = None


def consultar(sql, parametros=None):
    global _conexao
    for tentativa in (1, 2):
        try:
            if _conexao is None or _conexao.closed:
                _conexao = conectar_banco()
            with _conexao.cursor() as cursor:
                cursor.execute(sql, parametros)
                colunas = [c.name for c in cursor.description]
                linhas = [dict(zip(colunas, linha)) for linha in cursor.fetchall()]
            _conexao.rollback()  # só leitura: encerra a transação
            return linhas
        except Exception:
            try:
                _conexao.close()
            except Exception:
                pass
            _conexao = None
            if tentativa == 2:
                raise


def montar_estado():
    agora = time.time()
    if _cache["dados"] is not None and agora - _cache["quando"] < SEGUNDOS_DE_CACHE:
        return _cache["dados"]

    status = {linha["nome"]: linha for linha in consultar("SELECT * FROM agentes_status")}
    agentes = []
    for nome, rotulo in AGENTES.items():
        linha = status.get(nome, {})
        agentes.append({
            "nome": nome,
            "rotulo": rotulo,
            "estado": linha.get("estado", "desligado"),
            "detalhe": linha.get("detalhe", "ainda não trabalhou"),
            "atualizado_em": linha.get("atualizado_em"),
            "ultimo_fim": linha.get("ultimo_fim"),
        })

    contagens = consultar("""
        SELECT count(*)                                              AS total,
               count(*) FILTER (WHERE aprovada)                      AS aprovadas,
               count(*) FILTER (WHERE notificada_em IS NOT NULL)     AS avisadas,
               count(*) FILTER (WHERE decisao = 'candidatei')        AS candidatei,
               count(*) FILTER (WHERE decisao = 'sem_interesse')     AS sem_interesse,
               count(*) FILTER (WHERE coletada_em >= current_date)   AS hoje
        FROM vagas
    """)[0]

    ultimas = consultar("""
        SELECT id, titulo, empresa, nota, fonte, decisao, url, coletada_em
        FROM vagas
        WHERE aprovada AND nota IS NOT NULL AND decisao IS DISTINCT FROM 'sem_interesse'
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= current_date)
        ORDER BY coletada_em DESC, nota DESC
        LIMIT 8
    """)

    dados = {"agentes": agentes, "contagens": contagens, "ultimas": ultimas,
             "agora": datetime.now().astimezone()}
    _cache.update(quando=agora, dados=dados)
    return dados


def para_json(valor):
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, Decimal):
        return float(valor)
    raise TypeError(type(valor))


class Pedido(BaseHTTPRequestHandler):
    def autorizado(self):
        senha = os.getenv("PAINEL_SENHA")
        if not senha:
            return True
        cabecalho = self.headers.get("Authorization", "")
        if cabecalho.startswith("Basic "):
            try:
                _, _, recebida = base64.b64decode(cabecalho[6:]).decode("utf-8").partition(":")
                if hmac.compare_digest(recebida, senha):
                    return True
            except Exception:
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="escritorio"')
        self.end_headers()
        return False

    def responder(self, codigo, tipo, corpo):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        if not self.autorizado():
            return
        caminho = self.path.split("?")[0]
        if caminho in ("/", "/index.html"):
            self.responder(200, "text/html; charset=utf-8", PAGINA.read_bytes())
        elif caminho == "/api/estado":
            try:
                corpo = json.dumps(montar_estado(), default=para_json, ensure_ascii=False)
                self.responder(200, "application/json; charset=utf-8", corpo.encode("utf-8"))
            except Exception as erro:
                corpo = json.dumps({"erro": f"banco indisponível: {erro.__class__.__name__}"})
                self.responder(503, "application/json; charset=utf-8", corpo.encode("utf-8"))
        else:
            self.responder(404, "text/plain; charset=utf-8", b"nao encontrado")

    def log_message(self, formato, *args):
        pass  # não enche o log com cada pedido da página


def main():
    host = os.getenv("PAINEL_HOST", "127.0.0.1")
    porta = int(os.getenv("PAINEL_PORTA", "8080"))
    servidor = ThreadingHTTPServer((host, porta), Pedido)
    print(f"Escritório no ar, escutando em {host}:{porta}. Abra http://127.0.0.1:{porta}  (Ctrl+C para parar)",
          flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nEscritório fechado.")


if __name__ == "__main__":
    main()
