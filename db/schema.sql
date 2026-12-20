-- Esquema do banco do monitor de vagas.
-- O coletor e a triagem executam este arquivo toda vez que rodam;
-- "IF NOT EXISTS" evita erro quando a tabela ou a coluna já existe.

CREATE TABLE IF NOT EXISTS vagas (
    id               SERIAL PRIMARY KEY,
    fonte            TEXT        NOT NULL,          -- ex.: 'gupy'
    id_externo       TEXT        NOT NULL,          -- id da vaga no site de origem
    titulo           TEXT        NOT NULL,
    empresa          TEXT,
    tipo             TEXT,                          -- ex.: vacancy_type_internship
    modelo_trabalho  TEXT,                          -- remote, hybrid, on-site
    cidade           TEXT,
    estado           TEXT,
    url              TEXT        NOT NULL,
    descricao        TEXT,
    publicada_em     TIMESTAMPTZ,
    prazo_inscricao  TIMESTAMPTZ,
    termo_busca      TEXT,                          -- termo que encontrou a vaga
    aprovada         BOOLEAN     NOT NULL,          -- passou nos filtros?
    motivo           TEXT,                          -- por que foi aprovada ou descartada
    coletada_em      TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- Esta regra é o que impede vaga repetida:
    -- a mesma vaga da mesma fonte só pode existir uma vez.
    CONSTRAINT vagas_fonte_id_unico UNIQUE (fonte, id_externo)
);

-- Etapa 2: triagem (nota de compatibilidade com o currículo).
-- ADD COLUMN IF NOT EXISTS acrescenta as colunas sem apagar as vagas que já estão no banco.
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS nota           NUMERIC(3,1);  -- 0.0 a 10.0
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS area           TEXT;          -- suporte, cybersecurity ou misto
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS justificativa  TEXT;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS triada_em      TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_vagas_aprovada    ON vagas (aprovada);
CREATE INDEX IF NOT EXISTS idx_vagas_coletada_em ON vagas (coletada_em);
CREATE INDEX IF NOT EXISTS idx_vagas_nota        ON vagas (nota);

-- Etapa 3: alertas no Telegram. Guarda quando a vaga foi avisada, para não avisar duas vezes.
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS notificada_em  TIMESTAMPTZ;

-- Etapa 6: currículo adaptado. Guarda quando o currículo e a carta da vaga foram gerados.
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS documentos_em  TIMESTAMPTZ;

-- Etapa 9: sua decisão sobre a vaga, pelos botões do Telegram.
-- decisao: 'candidatei' (👍) ou 'sem_interesse' (👎). Vazio = ainda não decidiu.
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS decisao             TEXT;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS decidida_em         TIMESTAMPTZ;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS mensagem_telegram   BIGINT;  -- id da mensagem do alerta

-- Etapa 10: escritório 2D. Cada parte do monitor (agente) grava aqui o que está fazendo.
CREATE TABLE IF NOT EXISTS agentes_status (
    nome           TEXT PRIMARY KEY,               -- ex.: 'gupy', 'triagem', 'bot'
    estado         TEXT NOT NULL,                  -- trabalhando, parado ou erro
    detalhe        TEXT,                           -- frase curta mostrada no balão
    atualizado_em  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ultimo_fim     TIMESTAMPTZ                     -- quando terminou o último trabalho
);

-- Etapa 10b: o que aconteceu, para o painel "O que está acontecendo" do escritório 2D.
CREATE TABLE IF NOT EXISTS eventos (
    id         SERIAL PRIMARY KEY,
    agente     TEXT        NOT NULL,
    texto      TEXT        NOT NULL,
    criado_em  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_eventos_criado_em ON eventos (criado_em);

-- Etapa 11: etapas da candidatura (entrevista, reprovado, sem resposta, aprovado).
-- Cada clique num botão grava uma linha aqui, com a data. O ↩️ Desfazer apaga a última.
CREATE TABLE IF NOT EXISTS decisoes_historico (
    id       SERIAL PRIMARY KEY,
    vaga_id  INTEGER     NOT NULL,
    decisao  TEXT        NOT NULL,
    em       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_decisoes_historico_vaga ON decisoes_historico (vaga_id);

-- Etapa 12: resumo diário. Cada execução do monitor.py grava uma linha aqui.
CREATE TABLE IF NOT EXISTS execucoes (
    id           SERIAL PRIMARY KEY,
    iniciada_em  TIMESTAMPTZ NOT NULL,
    falhas       TEXT        NOT NULL DEFAULT ''    -- passos que deram erro, separados por vírgula
);
CREATE INDEX IF NOT EXISTS idx_execucoes_iniciada_em ON execucoes (iniciada_em);
