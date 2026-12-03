-- Esquema do banco do monitor de vagas.
-- O coletor executa este arquivo toda vez que roda; "IF NOT EXISTS" evita erro.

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

CREATE INDEX IF NOT EXISTS idx_vagas_aprovada    ON vagas (aprovada);
CREATE INDEX IF NOT EXISTS idx_vagas_coletada_em ON vagas (coletada_em);
