"""
Perfil usado pela triagem: suas habilidades e o que pesa contra.

Este arquivo vai para o GitHub, então NÃO coloque aqui dados pessoais
(nome, telefone, e-mail, endereço). Só habilidades e pesos.

Como funciona:
- Cada item tem um nome (o que aparece na justificativa), os padrões procurados
  no texto da vaga e um peso.
- Os padrões são procurados no texto em minúsculas e SEM acento
  (ex.: "seguranca da informacao", não "segurança da informação").
- "\\b" nos padrões significa "palavra inteira" (ex.: r"\\bti\\b" não pega "partida").
- Para ajustar a nota, mude os pesos ou acrescente itens. Depois rode
  "python -m app.triagem.triagem --refazer" para recalcular as vagas antigas.
"""

# Ano em que você termina a faculdade (fim de 2027, depois das 200 horas de estágio obrigatório).
# Vagas que pedem formatura depois disso perdem pontos.
ANO_FORMATURA = 2027

# Quantos semestres ainda faltam até a formatura (2027 inteiro = 2).
# Vagas que pedem que falte MAIS do que isso perdem pontos; "falte 1 ano" ainda serve.
SEMESTRES_RESTANTES = 2

# ---------------------------------------------------------------------------
# O que você TEM (soma pontos quando a vaga pede)
# ---------------------------------------------------------------------------
HABILIDADES = [
    # Sistemas e suporte
    {"nome": "Linux",              "padroes": [r"\blinux\b", r"\bubuntu\b", r"\bdebian\b", r"\bcentos\b"], "peso": 1.0},
    {"nome": "Windows",            "padroes": [r"\bwindows\b"], "peso": 1.0},
    {"nome": "redes",              "padroes": [r"\bredes\b", r"tcp/?ip", r"\bdns\b", r"\bdhcp\b", r"\bvpn\b", r"\bfirewall", r"\bnetwork"], "peso": 1.0},
    {"nome": "hardware e manutenção", "padroes": [r"hardware", r"manutencao de (computadores|micro|equipamentos)", r"montagem",
                                     r"dispositivos moveis", r"mobile devices?"], "peso": 0.5},
    {"nome": "atendimento ao usuário", "padroes": [r"atendimento (ao|a) usuario", r"suporte (ao|a) usuario", r"help ?desk", r"service ?desk", r"chamados",
                                       r"\btickets?\b", r"apoiar (os )?(colaboradores|usuarios)", r"support (employees|users)"], "peso": 0.8},
    {"nome": "diagnóstico de problemas", "padroes": [r"diagnostic", r"resolucao de problemas", r"troubleshoot"], "peso": 0.5},
    {"nome": "Pacote Office",      "padroes": [r"pacote office", r"microsoft office", r"office applications", r"microsoft 365", r"office 365"], "peso": 0.4},
    {"nome": "servidores e nuvem", "padroes": [r"servidor", r"\bcloud\b", r"nuvem", r"\boci\b", r"oracle cloud"], "peso": 0.8},

    # Programação e banco de dados
    {"nome": "Python",             "padroes": [r"\bpython\b"], "peso": 0.8},
    {"nome": "Shell Script",       "padroes": [r"shell", r"\bbash\b", r"powershell", r"\bscripts?\b"], "peso": 0.6},
    {"nome": "Java",               "padroes": [r"\bjava\b", r"spring"], "peso": 0.4},
    {"nome": "SQL / banco de dados", "padroes": [r"\bsql\b", r"mysql", r"postgres", r"banco de dados"], "peso": 0.5},
    {"nome": "automação",          "padroes": [r"automacao", r"automatizar"], "peso": 0.4},

    # Segurança
    {"nome": "segurança da informação", "padroes": [r"seguranca da informacao", r"ciberseguranca", r"cyber ?security", r"\binfosec\b"], "peso": 1.0},
    {"nome": "pentest",            "padroes": [r"pentest", r"teste de intrusao", r"testes? de invasao", r"ethical hacking", r"vulnerabilidade"], "peso": 1.0},
    {"nome": "monitoramento / SOC", "padroes": [r"\bsoc\b", r"\bsiem\b", r"monitoramento", r"incidentes?", r"blue team"], "peso": 0.8},

    # Formação e idioma
    {"nome": "seu curso (Eng. Computação ou áreas afins)", "padroes": [r"engenharia da computacao", r"engenharia de computacao", r"areas? correlatas?",
                                                          r"areas? afins", r"areas? relacionadas?", r"computer engineering", r"related it field"], "peso": 0.5},
    {"nome": "inglês",             "padroes": [r"ingles (basico|intermediario|tecnico)", r"leitura (em|de) ingles"], "peso": 0.3},
]

# Teto de pontos que as habilidades podem somar (para uma vaga cheia de palavras não passar de 10).
TETO_HABILIDADES = 5.0

# ---------------------------------------------------------------------------
# O que você AINDA NÃO TEM (tira pontos quando a vaga pede)
# ---------------------------------------------------------------------------
REQUISITOS_FALTANDO = [
    {"nome": "AWS",                "padroes": [r"\baws\b", r"amazon web services"], "peso": -0.7},
    {"nome": "Azure",              "padroes": [r"\bazure\b"], "peso": -0.5},
    {"nome": "Cisco/CCNA",         "padroes": [r"\bccna\b", r"cisco"], "peso": -0.5},
    # Só desconta um pouco: vale tentar mesmo assim (ex.: Danfoss pede e continua boa para você).
    {"nome": "inglês avançado",    "padroes": [r"ingles (avancado|fluente)", r"fluencia em ingles", r"advanced english", r"fluent english", r"english fluency"], "peso": -1.0},
    {"nome": "espanhol",           "padroes": [r"espanhol"], "peso": -0.5},
    {"nome": "CNH / carro",        "padroes": [r"\bcnh\b", r"carro proprio", r"veiculo proprio"], "peso": -1.0},
    {"nome": "viagens",            "padroes": [r"disponibilidade para viagens?"], "peso": -0.5},
    {"nome": "desenvolvimento front-end", "padroes": [r"react", r"angular", r"front-?end"], "peso": -0.5},
]

# ---------------------------------------------------------------------------
# Área da vaga (para escolher depois qual versão do currículo usar)
# ---------------------------------------------------------------------------
PALAVRAS_AREA = {
    "suporte": [r"suporte", r"help ?desk", r"service ?desk", r"\bn1\b", r"infraestrutura",
                r"atendimento", r"chamados", r"manutencao", r"hardware", r"\bsupport\b", r"\btickets?\b"],
    "cybersecurity": [r"seguranca da informacao", r"ciberseguranca", r"cyber", r"\bsoc\b",
                      r"pentest", r"vulnerabilidade", r"\bsiem\b", r"blue team", r"infosec",
                      r"incidentes? de seguranca", r"secops", r"information security"],
}

# ---------------------------------------------------------------------------
# Áreas FORA do seu foco (tira pontos quando a descrição é disso)
# ---------------------------------------------------------------------------
# Você quer suporte e cybersecurity. Muita vaga com título genérico ("Estágio em TI",
# "Estagiário de Tecnologia da Informação") é, na descrição, de outra coisa.
# - "minimo": quantos padrões diferentes precisam aparecer para contar (evita cair por uma palavra solta).
# - "tira_bonus_titulo": se True, o título genérico ("TI", "Tecnologia") deixa de ganhar o bônus.
# Exemplos reais em dados/exemplos_triagem/ (confira com: python -m app.triagem.exemplos).
FORA_DO_FOCO = [
    {"nome": "inteligência artificial / prompts",
     "padroes": [r"inteligencia artificial", r"\bprompts?\b", r"chatgpt", r"\bgemini\b", r"agentes? de (ia|inteligencia)",
                 r"\bn8n\b", r"zapier", r"assistentes? virtua", r"machine learning", r"\bllm"],
     "minimo": 2, "peso": -2.5, "tira_bonus_titulo": True},
    {"nome": "desenvolvimento de software",
     "padroes": [r"desenvolvimento de (software|sistemas|aplicacoes)", r"javascript", r"typescript", r"\bapis?\b",
                 r"front-?end", r"back-?end", r"full-?stack", r"programador"],
     "minimo": 2, "peso": -1.0, "tira_bonus_titulo": True},
    {"nome": "dados / BI",
     "padroes": [r"ciencia de dados", r"engenharia de dados", r"analise de dados", r"power ?bi", r"dashboards?", r"data science"],
     "minimo": 3, "peso": -1.0, "tira_bonus_titulo": True},
    # ERP e rotina administrativa: tem um pouco de suporte ao usuário, então só desconta um pouco.
    {"nome": "ERP / cadastros e relatórios",
     "padroes": [r"\berp\b", r"sistema (integrado|de gestao)", r"cadastro", r"\bexcel\b", r"planilhas?",
                 r"relatorios", r"estoque"],
     "minimo": 3, "peso": -0.5, "tira_bonus_titulo": False},
]
