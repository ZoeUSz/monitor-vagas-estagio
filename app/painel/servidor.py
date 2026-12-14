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
from app.alertas.decisoes import CANDIDATURAS, DECISOES, MudancaInvalida, mudar_decisao
from app.alertas.telegram import chamar_telegram, teclado_decisao
from app.status import AGENTES, evento
from app.util import nome_da_origem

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
               count(*) FILTER (WHERE decisao = ANY(%s))             AS candidatei,
               count(*) FILTER (WHERE decisao = 'entrevista')        AS entrevista,
               count(*) FILTER (WHERE decisao = 'reprovado')         AS reprovado,
               count(*) FILTER (WHERE decisao = 'aprovado')          AS aprovado,
               count(*) FILTER (WHERE decisao = 'sem_interesse')     AS sem_interesse,
               count(*) FILTER (WHERE coletada_em >= current_date)   AS hoje
        FROM vagas
    """, (list(CANDIDATURAS),))[0]

    # Mesmo corte de nota do alerta do Telegram (NOTA_MINIMA_ALERTA no .env, padrão 7).
    # As que você marcou 👍 continuam aparecendo mesmo abaixo do corte.
    nota_minima = float(os.getenv("NOTA_MINIMA_ALERTA") or 7)
    ultimas = consultar("""
        SELECT id, titulo, empresa, nota, fonte, decisao, url, coletada_em
        FROM vagas
        WHERE aprovada AND nota IS NOT NULL AND decisao IS DISTINCT FROM 'sem_interesse'
          AND (nota >= %s OR decisao = ANY(%s))
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= current_date)
        ORDER BY coletada_em DESC, nota DESC
        LIMIT 8
    """, (nota_minima, list(CANDIDATURAS)))

    # Número na plaquinha de cada sala: o que aquele agente fez hoje.
    salas = consultar("""
        SELECT count(*) FILTER (WHERE coletada_em >= current_date AND fonte = 'gupy')            AS gupy,
               count(*) FILTER (WHERE coletada_em >= current_date
                                AND fonte NOT IN ('gupy', 'jooble', 'manual'))                            AS email,
               count(*) FILTER (WHERE coletada_em >= current_date AND fonte = 'jooble')          AS jooble,
               count(*) FILTER (WHERE triada_em >= current_date)                                 AS triagem,
               count(*) FILTER (WHERE notificada_em >= current_date)                             AS telegram,
               count(*) FILTER (WHERE documentos_em >= current_date)                             AS curriculo,
               count(*) FILTER (WHERE notificada_em IS NOT NULL AND decisao IS NULL
                                AND (prazo_inscricao IS NULL OR prazo_inscricao >= current_date)) AS bot
        FROM vagas
    """)[0]

    # A vaga avisada mais recente que ainda espera 👍/👎 (aparece no balão do Mensageiro).
    pendente = consultar("""
        SELECT id, titulo, empresa, nota, url, fonte FROM vagas
        WHERE notificada_em IS NOT NULL AND decisao IS NULL
          AND (prazo_inscricao IS NULL OR prazo_inscricao >= current_date)
        ORDER BY notificada_em DESC, nota DESC
        LIMIT 1
    """)

    # Nome bonito da origem de cada vaga (ex.: 'indeed' -> 'e-mail do Indeed').
    for vaga in ultimas + pendente:
        vaga["origem"] = nome_da_origem(vaga.get("fonte"))
        vaga["etapa"] = DECISOES.get(vaga.get("decisao"))

    eventos = consultar("SELECT id, agente, texto, criado_em FROM eventos ORDER BY id DESC LIMIT 12")

    dados = {"agentes": agentes, "contagens": contagens, "ultimas": ultimas, "salas": salas,
             "pendente": pendente[0] if pendente else None, "eventos": eventos, "nota_minima": nota_minima,
             "agora": datetime.now().astimezone()}
    _cache.update(quando=agora, dados=dados)
    return dados


def gravar_decisao(id_vaga, acao):
    """
    Mesma coisa que o botão do Telegram: muda a etapa e troca os botões da mensagem
    no Telegram, para os dois lugares mostrarem o mesmo. Devolve o título da vaga (ou None).
    Levanta MudancaInvalida se a ação não vale para a etapa atual.
    """
    global _conexao
    if _conexao is None or _conexao.closed:
        _conexao = conectar_banco()
    try:
        with _conexao.cursor() as cursor:
            resultado = mudar_decisao(cursor, id_vaga, acao)
        _conexao.commit()
    except Exception:
        _conexao.rollback()
        raise
    if resultado is None:
        return None
    titulo, decisao, id_mensagem = resultado

    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if token and chat_id and id_mensagem:
        try:
            chamar_telegram(token, "editMessageReplyMarkup", {
                "chat_id": chat_id, "message_id": id_mensagem,
                "reply_markup": teclado_decisao(id_vaga, decisao),
            })
        except Exception as erro:
            if "not modified" not in str(erro):
                print(f"[aviso] não consegui trocar os botões no Telegram: {erro}", flush=True)

    rotulo = DECISOES[decisao] if decisao else "↩️ desfeito"
    evento("telegram", f"{rotulo} (pelo escritório): {titulo[:70]}")
    _cache["dados"] = None  # a página vê a mudança na próxima pergunta
    return titulo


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

    def mesma_origem(self):
        """
        Só aceita o clique se vier da própria página do escritório, aberta em 127.0.0.1/localhost
        (pelo túnel SSH ou no PC). Impede que outro site mande decisões pelo seu navegador.
        """
        host = self.headers.get("Host", "")
        nome = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
        if nome not in ("127.0.0.1", "localhost", "[::1]"):
            return False
        origem = self.headers.get("Origin")
        if origem is not None and origem != f"http://{host}":
            return False
        return self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json"

    def do_POST(self):
        if not self.autorizado():
            return
        if self.path.split("?")[0] != "/api/decisao":
            self.responder(404, "text/plain; charset=utf-8", b"nao encontrado")
            return
        if not self.mesma_origem():
            self.responder(403, "application/json; charset=utf-8", b'{"erro": "origem recusada"}')
            return
        try:
            tamanho = min(int(self.headers.get("Content-Length") or 0), 1000)
            pedido = json.loads(self.rfile.read(tamanho) or b"{}")
            id_vaga = int(pedido.get("id"))
            decisao = pedido.get("decisao") or "desfazer"
            if decisao != "desfazer" and decisao not in DECISOES:
                raise ValueError("decisão desconhecida")
        except (TypeError, ValueError):
            self.responder(400, "application/json; charset=utf-8", b'{"erro": "pedido invalido"}')
            return
        try:
            titulo = gravar_decisao(id_vaga, decisao)
        except MudancaInvalida as aviso:
            corpo = json.dumps({"erro": str(aviso)}, ensure_ascii=False)
            self.responder(409, "application/json; charset=utf-8", corpo.encode("utf-8"))
            return
        except Exception as erro:
            corpo = json.dumps({"erro": f"banco indisponível: {erro.__class__.__name__}"})
            self.responder(503, "application/json; charset=utf-8", corpo.encode("utf-8"))
            return
        if titulo is None:
            self.responder(404, "application/json; charset=utf-8", b'{"erro": "vaga nao encontrada"}')
            return
        corpo = json.dumps({"ok": True, "titulo": titulo}, ensure_ascii=False)
        self.responder(200, "application/json; charset=utf-8", corpo.encode("utf-8"))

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
