"""Aprendizado de máquina do canal: coleta de características, base de dados e escolha por bandido.

O que existe aqui (docs/APRENDIZADO.md explica o porquê de cada peça):
- caracteristicas: uma linha por vídeo publicado (longo ou Short), com o que decidimos ao produzir: linha
  editorial, entidade, tipo de gancho (abertura), estrutura, duração, posição do corte na história, família e
  texto da miniatura, forma do título, dia e hora de publicação. São as variáveis de entrada do modelo.
- metricas_redes: fotografias diárias de Facebook, Instagram, TikTok e Threads, trazidas pelas tarefas agendadas
  (scripts/importar_redes.py). As do YouTube continuam em metricas_video (metricas.py).
- dataset(): junta características e resultados (D+1, D+7, D+28 do YouTube; D+n mais próximo nas outras redes).
- Bandido de Thompson: para cada decisão de produção (tipo de gancho, linha editorial), sorteia da posterior de
  cada braço e escolhe o maior. Braço sem dado sorteia da priori larga, então ainda é explorado; braço que vai
  bem é escolhido mais vezes. É o "modelo" enquanto a amostra é pequena (n < 30 longos). Com 30 ou mais, o
  relatório passa a trazer também a regressão (resumo_regressao), conforme docs/experimentos.json.

Nada aqui gasta dinheiro nem chama modelo pago: é estatística sobre o banco de estado.
"""
import json
import math
import random
import re
from datetime import date, datetime, timedelta, timezone

SQL = """
CREATE TABLE IF NOT EXISTS caracteristicas (
  video_id          TEXT PRIMARY KEY,   -- id no YouTube
  episodio          TEXT,
  formato           TEXT,               -- longo | short
  corte             INTEGER,            -- só Shorts: 1, 2, 3
  corte_posicao     REAL,               -- só Shorts: bloco inicial / total de blocos (0 = começo, 1 = fim)
  linha             TEXT,
  entidade          TEXT,
  abertura          TEXT,
  estrutura         TEXT,
  duracao_s         REAL,
  miniatura_familia TEXT,
  miniatura_texto   TEXT,
  formato_visual    TEXT,               -- só longos: base | cartao_fonte (cartão de fonte na tela desde 1/12/2026)
  titulo            TEXT,
  titulo_chars      INTEGER,
  titulo_pergunta   INTEGER,
  titulo_numero     INTEGER,
  titulo_nome_entidade INTEGER,
  dia_semana        INTEGER,            -- 0 = segunda, no fuso de Brasília
  hora              INTEGER,
  publicado_em      TEXT,
  atualizado_em     TEXT
);
CREATE TABLE IF NOT EXISTS metricas_redes (
  plataforma   TEXT NOT NULL,           -- facebook | instagram | tiktok | threads
  post_id      TEXT NOT NULL,
  dia          TEXT NOT NULL,           -- data da fotografia (AAAA-MM-DD, Brasília)
  publicado_em TEXT,
  episodio     TEXT,
  corte        INTEGER,
  formato      TEXT,                    -- reel | longo
  texto        TEXT,
  dados        TEXT NOT NULL,           -- JSON: views, alcance, curtidas, comentarios, compartilhamentos, ...
  PRIMARY KEY (plataforma, post_id, dia)
);
"""

BRASILIA = -3   # sem horário de verão desde 2019


CARTAO_FONTE_DESDE = '2026-12-01'


def preparar(con):
    con.executescript(SQL)
    cols = [r[1] for r in con.execute('PRAGMA table_info(caracteristicas)')]
    if 'formato_visual' not in cols:       # banco criado antes de 28/11/2026
        con.execute('ALTER TABLE caracteristicas ADD COLUMN formato_visual TEXT')


def formato_visual(publicado_em: str | None) -> str | None:
    if not publicado_em:
        return None
    return 'cartao_fonte' if publicado_em[:10] >= CARTAO_FONTE_DESDE else 'base'


# ---------------- características ----------------

def forma_do_titulo(titulo: str, entidade: str | None = None) -> dict:
    t = (titulo or '').replace(' #shorts', '').strip()
    return {
        'titulo_chars': len(t),
        'titulo_pergunta': int('?' in t),
        'titulo_numero': int(bool(re.search(r'\d', t))),
        'titulo_nome_entidade': int(bool(entidade) and entidade.split()[0].lower() in t.lower()),
    }


def quando(publicado_em: str) -> dict:
    """Dia da semana e hora em Brasília, a partir do ISO do YouTube (UTC)."""
    if not publicado_em:
        return {'dia_semana': None, 'hora': None}
    dt = datetime.fromisoformat(publicado_em.replace('Z', '+00:00')) + timedelta(hours=BRASILIA)
    return {'dia_semana': dt.weekday(), 'hora': dt.hour}


def posicao_do_corte(blocos, total_blocos: int) -> float | None:
    try:
        ini = int(str(blocos[0]))
    except (TypeError, ValueError, IndexError):
        return None
    if not total_blocos:
        return None
    return round(max(0, ini - 1) / total_blocos, 3)


def salvar(con, linha: dict):
    preparar(con)
    cols = [r[1] for r in con.execute('PRAGMA table_info(caracteristicas)')]
    linha = {**{c: None for c in cols}, **{k: v for k, v in linha.items() if k in cols}}
    linha['atualizado_em'] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con.execute(f'INSERT OR REPLACE INTO caracteristicas ({",".join(cols)}) VALUES ({",".join("?" * len(cols))})',
                [linha[c] for c in cols])


def montar_longo(ep: dict, meta: dict, video: dict, familia_ativa: str | None = None) -> dict:
    """ep: linha de episodes+topics; meta: metadados.json do release; video: linha de videos_canal."""
    ent = ep.get('protagonista')
    textos = meta.get('thumbnails_textos') or []
    return {
        'video_id': video['video_id'], 'episodio': ep['episode_id'], 'formato': 'longo',
        'linha': meta.get('linha') or ep.get('linha'), 'entidade': ent,
        'abertura': ep.get('abertura') or ep.get('t_abertura'), 'estrutura': ep.get('estrutura') or ep.get('t_estrutura'),
        'duracao_s': video.get('duracao_s'), 'miniatura_familia': familia_ativa,
        'miniatura_texto': ' '.join(textos[0]) if textos else None,
        'formato_visual': formato_visual(video.get('publicado_em')),
        'titulo': video.get('titulo'), 'publicado_em': video.get('publicado_em'),
        **forma_do_titulo(video.get('titulo'), ent), **quando(video.get('publicado_em')),
    }


def montar_short(ep: dict, corte: dict, n: int, total_blocos: int, video: dict, meta: dict) -> dict:
    ent = ep.get('protagonista')
    return {
        'video_id': video['video_id'], 'episodio': ep['episode_id'], 'formato': 'short', 'corte': n,
        'corte_posicao': posicao_do_corte(corte.get('blocos'), total_blocos),
        'linha': meta.get('linha') or ep.get('linha'), 'entidade': ent,
        'abertura': ep.get('abertura') or ep.get('t_abertura'), 'estrutura': ep.get('estrutura') or ep.get('t_estrutura'),
        'duracao_s': video.get('duracao_s') or corte.get('duracao_s'),
        'miniatura_texto': ' '.join(corte.get('capa') or []) or None,
        'titulo': video.get('titulo'), 'publicado_em': video.get('publicado_em'),
        **forma_do_titulo(video.get('titulo'), ent), **quando(video.get('publicado_em')),
    }


# ---------------- outras redes ----------------

CAMPOS_REDES = ('views', 'alcance', 'curtidas', 'comentarios', 'compartilhamentos', 'salvamentos',
                'tempo_medio_s', 'assistiu_tudo', 'impressoes')


def importar(con, registros: list, dia: str) -> int:
    """Grava as fotografias trazidas pela tarefa de coleta. Cada registro: plataforma, post_id, publicado_em,
    texto, formato e os campos de CAMPOS_REDES que a rede tiver. Liga ao episódio pelo título do corte."""
    preparar(con)
    cortes = _titulos_de_corte(con)
    n = 0
    for r in registros:
        if not r.get('plataforma') or not r.get('post_id'):
            continue
        texto = (r.get('texto') or '').strip()
        ep, corte = _identificar(texto, cortes)
        dados = {k: r.get(k) for k in CAMPOS_REDES if r.get(k) is not None}
        con.execute('INSERT OR REPLACE INTO metricas_redes VALUES (?,?,?,?,?,?,?,?,?)',
                    (r['plataforma'], str(r['post_id']), dia, r.get('publicado_em'), r.get('episodio') or ep,
                     r.get('corte') or corte, r.get('formato'), texto[:300], json.dumps(dados)))
        n += 1
    con.commit()
    return n


def _titulos_de_corte(con) -> dict:
    try:
        rows = con.execute("SELECT titulo, episodio, corte FROM caracteristicas WHERE formato='short'").fetchall()
    except Exception:   # noqa: BLE001
        return {}
    return {_norm(t.replace(' #shorts', '')): (ep, c) for t, ep, c in rows if t}


def _norm(s: str) -> str:
    return re.sub(r'\W+', ' ', (s or '').lower()).strip()


def _identificar(texto: str, cortes: dict):
    """(episódio, corte) do post pelo começo do texto. Se mais de um corte casar, não escolhe o primeiro: fica sem
    identificação (quarentena) até a tarefa de coleta trazer o episódio e o corte (auditoria S11-14)."""
    primeira = _norm(texto.split('\n')[0].split('. ')[0])
    if len(primeira) < 10:
        return None, None
    achados = {(ep, c) for tit, (ep, c) in cortes.items()
               if tit and (primeira.startswith(tit) or tit.startswith(primeira[:40]))}
    return next(iter(achados)) if len(achados) == 1 else (None, None)


# ---------------- base de dados para o modelo ----------------

def dataset(con, marco: str = 'D+7') -> list:
    """Uma linha por vídeo do YouTube com características + resultados do marco pedido."""
    preparar(con)
    out = []
    try:
        rows = con.execute('SELECT c.*, m.dados FROM caracteristicas c LEFT JOIN metricas_video m '
                           'ON m.video_id = c.video_id AND m.marco = ?', (marco,)).fetchall()
        cols = [d[0] for d in con.execute('SELECT c.*, 1 AS dados FROM caracteristicas c LIMIT 0').description]
    except Exception:   # noqa: BLE001  (sem metricas_video ainda)
        return out
    for r in rows:
        d = dict(zip(cols, r))
        res = json.loads(d.pop('dados')) if d.get('dados') else {}
        d['resultado'] = res
        # o título que estava no ar na fotografia vale mais que o atual: evita vazamento temporal (S11-22)
        no_ar = (res.get('no_ar') or {}).get('titulo')
        if no_ar and no_ar != d.get('titulo'):
            d['titulo_atual'] = d.get('titulo')
            d['titulo'] = no_ar
            d.update(forma_do_titulo(no_ar, d.get('entidade')))
        out.append(d)
    return out


def dia_brasilia(publicado_em: str) -> date:
    """Data de publicação em Brasília. O dia das fotografias das redes também é de Brasília (S11-04)."""
    if len(publicado_em) == 10:
        return date.fromisoformat(publicado_em)
    instante = datetime.fromisoformat(publicado_em.replace('Z', '+00:00'))
    if instante.tzinfo is None:
        return instante.date()
    return (instante.astimezone(timezone.utc) + timedelta(hours=BRASILIA)).date()


def dataset_redes(con, dias_desde: int = 7, tolerancia_dias: int | None = None) -> list:
    """Fotografia mais próxima de D+dias_desde de cada post das outras redes, com características do episódio.
    Com tolerancia_dias, post sem fotografia nessa janela fica de fora: sem ela, um post lido só 30 dias depois entrava
    na comparação como se fosse de 7 dias (ideia do PR GROWTH-01.1 do motor)."""
    preparar(con)
    melhores = {}
    for plat, pid, dia, pub, ep, corte, formato, dados in con.execute(
            'SELECT plataforma, post_id, dia, publicado_em, episodio, corte, formato, dados FROM metricas_redes'):
        if not pub:
            continue
        idade = (date.fromisoformat(dia) - dia_brasilia(pub)).days
        chave = (plat, pid)
        dist = abs(idade - dias_desde)
        if tolerancia_dias is not None and dist > tolerancia_dias:
            continue
        if chave not in melhores or dist < melhores[chave][0]:
            melhores[chave] = (dist, {'plataforma': plat, 'post_id': pid, 'idade': idade, 'episodio': ep,
                                      'corte': corte, 'formato': formato, **json.loads(dados)})
    return [v for _, v in melhores.values()]


# ---------------- bandido de Thompson ----------------

def posterior(obs: list, prior_media: float, prior_n: float, sigma: float) -> tuple:
    """Normal com variância conhecida: média ponderada pela priori e desvio que encolhe com n."""
    n = len(obs)
    media = (prior_n * prior_media + sum(obs)) / (prior_n + n)
    return media, sigma / math.sqrt(prior_n + n)


def thompson(bracos: dict, rng: random.Random, prior_media: float, prior_n: float = 1.0,
             sigma: float | None = None) -> str:
    """bracos = {nome: [observações]} → nome sorteado. sigma padrão: desvio do conjunto, ou 0,15."""
    tudo = [x for v in bracos.values() for x in v]
    if sigma is None:
        sigma = _desvio(tudo) or 0.15
    melhor, valor = None, -math.inf
    for nome, obs in bracos.items():
        m, s = posterior(obs, prior_media, prior_n, sigma)
        x = rng.gauss(m, s)
        if x > valor:
            melhor, valor = nome, x
    return melhor


def prob_melhor(bracos: dict, prior_media: float, prior_n: float = 1.0, sigma: float | None = None,
                simulacoes: int = 4000, semente: int = 7) -> dict:
    rng = random.Random(semente)
    cont = {k: 0 for k in bracos}
    for _ in range(simulacoes):
        cont[thompson(bracos, rng, prior_media, prior_n, sigma)] += 1
    return {k: v / simulacoes for k, v in cont.items()}


def _desvio(xs):
    if len(xs) < 3:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def observacoes(linhas: list, fator: str, metrica, bracos=None) -> dict:
    """Agrupa a métrica por valor do fator. metrica: nome no resultado ou função(linha) → float|None."""
    out = {b: [] for b in (bracos or [])}
    for l in linhas:
        k = l.get(fator)
        if k is None or (bracos and k not in bracos):
            continue
        v = metrica(l) if callable(metrica) else (l.get('resultado') or {}).get(metrica)
        if v is None:
            continue
        out.setdefault(k, []).append(float(v))
    return out


def escolher(con, fator: str, bracos: list, metrica, semente: str, minimo_por_braco: int = 2,
             formato: str = 'longo', prior_media: float | None = None) -> dict:
    """Decisão de produção: enquanto algum braço tem menos de `minimo_por_braco` observações, devolve None
    (quem chama usa a regra de exploração); depois, sorteio de Thompson reproduzível pela semente."""
    linhas = [l for l in dataset(con) if l.get('formato') == formato]
    obs = observacoes(linhas, fator, metrica, bracos)
    if min((len(v) for v in obs.values()), default=0) < minimo_por_braco:
        return {'escolha': None, 'motivo': 'explorando', 'n': {k: len(v) for k, v in obs.items()}}
    tudo = [x for v in obs.values() for x in v]
    pm = prior_media if prior_media is not None else sum(tudo) / len(tudo)
    rng = random.Random(semente)
    return {'escolha': thompson(obs, rng, pm), 'motivo': 'thompson', 'n': {k: len(v) for k, v in obs.items()},
            'p_melhor': prob_melhor(obs, pm)}


def fracao_assistida(l):
    """Fração média assistida do vídeo (averageViewPercentage / 100). 21/12/2026: a retenção aos 30 s vem vazia nos
    longos com poucas views (o Analytics não devolve a curva), e o teste do gancho (T3) nunca saía da exploração.
    O percentual assistido existe para todo longo medido."""
    v = (l.get('resultado') or {}).get('averageViewPercentage')
    return float(v) / 100 if v not in (None, '') else None


def log_views(l):
    v = (l.get('resultado') or {}).get('views')
    return math.log1p(float(v)) if v not in (None, '') else None


# ---------------- relatório ----------------

def resumo(con) -> list:
    """Linhas de markdown para o relatório semanal: o que os dados já dizem e com quanta certeza."""
    linhas = dataset(con)
    longos = [l for l in linhas if l.get('formato') == 'longo']
    shorts = [l for l in linhas if l.get('formato') == 'short']
    L = [f'- Base: {len(longos)} longos e {len(shorts)} Shorts com características; '
         f'{sum(1 for l in longos if l["resultado"])} longos com D+7.']
    for fator, metrica, rotulo, conj in (('abertura', fracao_assistida, '% assistida (fração)', longos),
                                         ('linha', log_views, 'views D+7 (log)', longos),
                                         ('corte', 'views', 'views D+7 do Short por corte', shorts)):
        obs = {k: v for k, v in observacoes(conj, fator, metrica).items() if v}
        if len(obs) < 2:
            continue
        tudo = [x for v in obs.values() for x in v]
        p = prob_melhor(obs, sum(tudo) / len(tudo))
        partes = [f'{k}: média {sum(v) / len(v):.2f} (n={len(v)}, P(melhor)={p[k]:.0%})'
                  for k, v in sorted(obs.items(), key=lambda kv: -p[kv[0]])]
        L.append(f'- {fator} × {rotulo}: ' + '; '.join(partes))
    redes = dataset_redes(con, tolerancia_dias=3)
    if redes:
        por = {}
        for r in redes:
            # o Facebook devolve as visualizações do Reel zeradas; o que mede lá são as impressões (21/12/2026: o
            # resumo dizia média 6 com Reels de 300 a 1.000 impressões)
            v = r.get('impressoes') if r['plataforma'] == 'facebook' and r.get('impressoes') is not None else r.get('views')
            if v not in (None, ''):      # ausente não é zero (auditoria S11-19)
                por.setdefault(r['plataforma'], []).append(float(v))
        L.append('- Outras redes (views perto de D+7; Facebook em impressões): ' + ', '.join(
            f'{k} {len(v)} posts, média {sum(v) / len(v):.0f}' for k, v in sorted(por.items())))
    if len(longos) >= 30:
        L += resumo_regressao(longos)
    else:
        L.append(f'- Regressão: começa com 30 longos com D+7 (hoje {sum(1 for l in longos if l["resultado"])}).')
    return L


def resumo_regressao(longos: list) -> list:
    """Mínimos quadrados com regularização leve (ridge) de log(views D+7) sobre variáveis indicadoras."""
    feitos = [l for l in longos if log_views(l) is not None]
    if len(feitos) < 30:
        return []
    fatores = ('abertura', 'linha', 'miniatura_familia')
    niveis = {f: sorted({l.get(f) for l in feitos if l.get(f)})[1:] for f in fatores}   # o primeiro é a base
    nomes = ['intercepto'] + [f'{f}={n}' for f in fatores for n in niveis[f]] + ['titulo_pergunta', 'dia_semana']
    X = [[1.0] + [float(l.get(f) == n) for f in fatores for n in niveis[f]]
         + [float(l.get('titulo_pergunta') or 0), float(l.get('dia_semana') or 0)] for l in feitos]
    y = [log_views(l) for l in feitos]
    b = _ridge(X, y, 1.0)
    top = sorted(zip(nomes[1:], b[1:]), key=lambda kv: -abs(kv[1]))[:5]
    return ['- Regressão (log views D+7): ' + ', '.join(f'{k} {v:+.2f}' for k, v in top)]


def _ridge(X, y, lam):
    p = len(X[0])
    A = [[sum(X[i][a] * X[i][b] for i in range(len(X))) + (lam if a == b and a else 0) for b in range(p)]
         for a in range(p)]
    v = [sum(X[i][a] * y[i] for i in range(len(X))) for a in range(p)]
    for c in range(p):                      # eliminação de Gauss com pivô parcial
        piv = max(range(c, p), key=lambda r: abs(A[r][c]))
        A[c], A[piv], v[c], v[piv] = A[piv], A[c], v[piv], v[c]
        if abs(A[c][c]) < 1e-12:
            continue
        for r in range(p):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
                v[r] -= f * v[c]
    return [v[i] / A[i][i] if abs(A[i][i]) > 1e-12 else 0.0 for i in range(p)]
