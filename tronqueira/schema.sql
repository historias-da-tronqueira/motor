-- Esquema do banco do Histórias da Tronqueira.
-- SQL portável: roda em SQLite (desenvolvimento e testes) e em Postgres/Supabase (produção).
-- Datas em texto ISO-8601 (UTC). Valores em centavos de real (inteiros) para não acumular erro de arredondamento.

-- ---------- Acervo (vem da fila P) ----------
CREATE TABLE IF NOT EXISTS sources (
  source_id      TEXT PRIMARY KEY,          -- SRC-L01-001
  lote           TEXT NOT NULL,
  title          TEXT,
  author         TEXT,
  url            TEXT NOT NULL,
  source_type    TEXT,
  strength       TEXT NOT NULL CHECK (strength IN ('forte','media','fraca')),
  rights_note    TEXT,
  raw_json       TEXT NOT NULL              -- registro completo, para auditoria
);

CREATE TABLE IF NOT EXISTS evidence_spans (
  span_id        TEXT PRIMARY KEY,
  source_id      TEXT NOT NULL REFERENCES sources(source_id),
  locator        TEXT,
  verified       INTEGER NOT NULL DEFAULT 0,
  paraphrase     TEXT NOT NULL,
  raw_json       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claims (
  claim_id       TEXT PRIMARY KEY,          -- CLM-E25-002
  pauta_id       TEXT NOT NULL,
  proposition    TEXT NOT NULL,
  status         TEXT NOT NULL CHECK (status IN ('supported','attested','disputed','unsupported')),
  narrative_use  TEXT NOT NULL,             -- afirmar | atribuir... | nao_usar
  sensitivity    TEXT,
  protected_narrative INTEGER NOT NULL DEFAULT 0, -- enredo criado por autor protegido: só citar
  narrative_origin TEXT,                    -- tradicao_recolhida | obra_autoral | NULL
  span_ids       TEXT NOT NULL,             -- JSON: lista de span_id
  raw_json       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pauta_verdicts (
  pauta_id       TEXT PRIMARY KEY,
  lote           TEXT NOT NULL,
  category       TEXT NOT NULL,
  premise        TEXT,
  cautions       TEXT,
  raw_json       TEXT NOT NULL
);

-- ---------- Produção ----------
CREATE TABLE IF NOT EXISTS topics (
  pauta_id       TEXT PRIMARY KEY,
  linha          TEXT NOT NULL,
  tradicao       TEXT,
  protagonista   TEXT NOT NULL,
  titulo         TEXT NOT NULL,
  category       TEXT NOT NULL,
  estrutura      TEXT,                      -- estrutura dramática proposta no banco de pautas
  abertura       TEXT,                      -- tipo de abertura proposto
  last_used_at   TEXT
);

CREATE TABLE IF NOT EXISTS episodes (
  episode_id     TEXT PRIMARY KEY,          -- EP-0001
  pauta_id       TEXT NOT NULL REFERENCES topics(pauta_id),
  estrutura      TEXT,
  abertura       TEXT,
  state          TEXT NOT NULL DEFAULT 'PAUTA',
  state_reason   TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS episode_events (  -- histórico de transições (auditoria)
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  episode_id     TEXT NOT NULL REFERENCES episodes(episode_id),
  from_state     TEXT,
  to_state       TEXT NOT NULL,
  reason         TEXT,
  at             TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS script_versions (
  script_id      TEXT PRIMARY KEY,          -- EP-0001-R1
  episode_id     TEXT NOT NULL REFERENCES episodes(episode_id),
  version        INTEGER NOT NULL,
  model          TEXT,
  prompt_hash    TEXT,
  body_json      TEXT NOT NULL,             -- roteiro estruturado (cenas e trechos)
  gate_result    TEXT,                      -- JSON do portão de fontes
  review_result  TEXT,                      -- JSON do revisor narrativo
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scenes (
  scene_id       TEXT PRIMARY KEY,          -- EP-0001-S03
  episode_id     TEXT NOT NULL REFERENCES episodes(episode_id),
  ordem          INTEGER NOT NULL,
  texto          TEXT NOT NULL,
  image_prompt   TEXT,
  movement       TEXT,
  audio_ms       INTEGER                    -- duração real, medida do áudio gerado
);

CREATE TABLE IF NOT EXISTS assets (
  asset_id       TEXT PRIMARY KEY,
  episode_id     TEXT REFERENCES episodes(episode_id),
  scene_id       TEXT,
  kind           TEXT NOT NULL,             -- audio | image | thumb | music
  r2_key         TEXT,
  provider       TEXT,
  op_id          TEXT,
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS renders (
  render_id      TEXT PRIMARY KEY,
  episode_id     TEXT NOT NULL REFERENCES episodes(episode_id),
  formato        TEXT NOT NULL,             -- longo_16x9 | corte_9x16 | srt
  r2_key         TEXT,
  validation     TEXT,
  created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS publications (
  publication_id TEXT PRIMARY KEY,
  episode_id     TEXT NOT NULL REFERENCES episodes(episode_id),
  platform       TEXT NOT NULL,
  external_id    TEXT,
  privacy        TEXT NOT NULL,             -- sempre explícito (o padrão da API do YouTube é público)
  scheduled_at   TEXT,
  status         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metrics (
  publication_id TEXT NOT NULL REFERENCES publications(publication_id),
  day            TEXT NOT NULL,             -- D+1, D+7, D+28
  views          INTEGER, avg_view_pct REAL, ctr REAL, subs INTEGER, revenue_cents INTEGER,
  PRIMARY KEY (publication_id, day)
);

-- ---------- Execução e dinheiro ----------
CREATE TABLE IF NOT EXISTS jobs (
  job_id         INTEGER PRIMARY KEY AUTOINCREMENT,
  episode_id     TEXT,
  stage          TEXT NOT NULL,
  attempt        INTEGER NOT NULL,
  status         TEXT NOT NULL,             -- running | ok | error
  error          TEXT,
  started_at     TEXT NOT NULL,
  finished_at    TEXT
);

-- Livro-caixa de operações externas pagas. Uma linha por operação lógica (op_id único).
-- A linha nasce ANTES da chamada externa; assim uma resposta perdida nunca vira cobrança em dobro.
CREATE TABLE IF NOT EXISTS operations (
  op_id          TEXT PRIMARY KEY,          -- ex.: EP-0001:S03:tts:v1
  provider       TEXT NOT NULL,
  status         TEXT NOT NULL CHECK (status IN ('pending','ok','failed_not_billed','unknown')),
  estimate_cents INTEGER NOT NULL,
  cost_cents     INTEGER,
  result_ref     TEXT,                      -- onde o resultado ficou (chave no R2, id do roteiro...)
  attempts       INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cost_events (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  op_id          TEXT NOT NULL REFERENCES operations(op_id),
  provider       TEXT NOT NULL,
  units          TEXT,                      -- JSON: tokens, caracteres, imagens
  cost_cents     INTEGER NOT NULL,
  at             TEXT NOT NULL
);
