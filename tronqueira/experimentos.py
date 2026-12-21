"""Testes T1 (estilo de miniatura) e T3 (tipo de gancho), conforme docs/experimentos.json.

T1: cada longo com duas miniaturas ou mais passa pela variante A nos dias 0 a 2 da estreia e pela B nos dias 3 a 5
(dia 0 = data da estreia, no fuso de Brasília). A ordem alterna entre episódios: na posição par do calendário,
A = miniatura 1 e B = 2; na ímpar, A = 2 e B = 1. Assim a queda natural de impressões depois da estreia não favorece
sempre a mesma miniatura. Do dia 8 em diante, com os dados das duas janelas já no Analytics (atraso de 1 a 2 dias),
o vídeo fica com a miniatura de maior CTR, desde que as duas janelas tenham o mínimo de impressões; senão volta à 1.

T3: o tipo de gancho é a "abertura" do roteiro (roteiro.ABERTURAS). Para o teste ter amostra dos quatro tipos,
episódio novo sem abertura definida recebe o tipo menos usado entre os episódios já prontos; no empate, fica o
padrão da pauta. A métrica é a retenção aos 30 s da fotografia D+7 (metricas.py).

Nenhum dos dois muda fato, fonte ou rótulo da história.
"""
import json
from datetime import date, timedelta

JANELA_DIAS = 3                 # A: dias 0-2; B: dias 3-5
DIA_DECISAO = 8                 # 5 + atraso do Analytics
IMPRESSOES_MIN = 100            # por janela, para o vencedor do vídeo valer
Z_MIN = 1.64                    # diferença de CTR com ~90% de confiança (unilateral) para declarar vencedora
PRONTOS = ('VALIDADO', 'AGENDADO', 'PUBLICADO', 'MONITORADO')

SQL = """
CREATE TABLE IF NOT EXISTS miniaturas_trocas (
  video_id   TEXT NOT NULL,
  episodio   TEXT NOT NULL,
  numero     INTEGER NOT NULL,     -- thumbnail_<numero>.jpg do release midia-<episodio>
  fase       TEXT NOT NULL,        -- A | B | vencedora | padrao
  trocado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS miniaturas_janelas (
  video_id    TEXT NOT NULL,
  variante    TEXT NOT NULL,       -- A | B
  numero      INTEGER NOT NULL,
  familia     TEXT,
  inicio      TEXT NOT NULL,
  fim         TEXT NOT NULL,
  impressoes  REAL,
  ctr         REAL,                -- em pontos percentuais, como o Analytics devolve
  PRIMARY KEY (video_id, variante)
);
"""


def preparar(con):
    con.executescript(SQL)


# ---------------- T1: miniatura ----------------

def ordem(posicao: int) -> dict:
    """Qual miniatura é A e qual é B, alternando pela posição do episódio no calendário."""
    return {'A': 1, 'B': 2} if posicao % 2 == 0 else {'A': 2, 'B': 1}


def janela(estreia: date, variante: str) -> tuple:
    ini = estreia + timedelta(days=0 if variante == 'A' else JANELA_DIAS)
    return ini, ini + timedelta(days=JANELA_DIAS - 1)


def fase(estreia: date, hoje: date) -> str | None:
    d = (hoje - estreia).days
    if d < 0:
        return 'A'                  # agendado: já entra com a variante A
    if d < JANELA_DIAS:
        return 'A'
    if d < 2 * JANELA_DIAS:
        return 'B'
    if d < DIA_DECISAO:
        return 'B'                  # espera os dados da janela B chegarem
    return 'decidir'


def resultado(janelas: dict) -> dict:
    """Decisão da T1 (auditoria S09-19/S12-12): {'numero', 'resultado'}.
    - 'sem_dados': falta janela ou impressões mínimas → fica a miniatura 1 (a que subiu com o vídeo);
    - 'inconclusivo': diferença de CTR pequena para a amostra (teste de duas proporções, z < Z_MIN) → fica a 1;
    - 'vencedora': a de CTR maior, com z ≥ Z_MIN. Empate nunca favorece A."""
    a, b = janelas.get('A'), janelas.get('B')
    if not a or not b or min(a.get('impressoes') or 0, b.get('impressoes') or 0) < IMPRESSOES_MIN:
        return {'numero': 1, 'resultado': 'sem_dados'}
    try:
        na, nb = float(a['impressoes']), float(b['impressoes'])
        pa, pb = float(a['ctr']) / 100, float(b['ctr']) / 100
    except (TypeError, ValueError, KeyError):
        return {'numero': 1, 'resultado': 'sem_dados'}
    pc = (pa * na + pb * nb) / (na + nb)
    ep = (pc * (1 - pc) * (1 / na + 1 / nb)) ** 0.5
    if ep == 0 or abs(pa - pb) / ep < Z_MIN:
        return {'numero': 1, 'resultado': 'inconclusivo'}
    return {'numero': a['numero'] if pa > pb else b['numero'], 'resultado': 'vencedora'}


def vencedora(janelas: dict) -> int:
    """Número da miniatura que fica (a 1 quando sem dados ou inconclusivo)."""
    return resultado(janelas)['numero']


def plano(posicao: int, estreia: date, hoje: date, miniaturas: int, janelas: dict | None = None) -> dict:
    """Miniatura que o vídeo deve estar mostrando hoje: {'numero', 'fase'}."""
    if miniaturas < 2:
        return {'numero': 1, 'fase': 'padrao'}
    f = fase(estreia, hoje)
    o = ordem(posicao)
    if f in ('A', 'B'):
        return {'numero': o[f], 'fase': f}
    r = resultado(janelas or {})
    return {'numero': r['numero'], 'fase': r['resultado']}


def ultima_troca(con, video_id: str):
    r = con.execute('SELECT numero, fase FROM miniaturas_trocas WHERE video_id=? ORDER BY rowid DESC LIMIT 1',
                    (video_id,)).fetchone()
    return (r[0], r[1]) if r else (1, 'padrao')   # a miniatura 1 sobe junto com o vídeo


def resumo_t1(con) -> list:
    """Pares (A, B) completos por família, para o relatório. Linhas de markdown."""
    preparar(con)
    pares = {}
    for vid, var, num, fam, imp, ctr in con.execute(
            'SELECT video_id, variante, numero, familia, impressoes, ctr FROM miniaturas_janelas'):
        pares.setdefault(vid, {})[var] = {'numero': num, 'familia': fam, 'impressoes': imp, 'ctr': ctr}
    completos = [p for p in pares.values() if 'A' in p and 'B' in p
                 and min(p['A']['impressoes'] or 0, p['B']['impressoes'] or 0) >= IMPRESSOES_MIN]
    L = [f'- T1 (miniatura): {len(completos)} de 10 pares válidos.']
    vitorias, inconclusivos = {}, 0
    for p in completos:
        r = resultado(p)
        if r['resultado'] != 'vencedora':
            inconclusivos += 1
            continue
        ganha = p['A'] if p['A']['numero'] == r['numero'] else p['B']
        vitorias[ganha['familia'] or '?'] = vitorias.get(ganha['familia'] or '?', 0) + 1
    if vitorias:
        L.append('  - vitórias por família: ' + ', '.join(f'{k} {v}' for k, v in sorted(vitorias.items())))
    if inconclusivos:
        L.append(f'  - inconclusivos (diferença pequena para a amostra): {inconclusivos}')
    return L


# ---------------- T3: gancho ----------------

def contagem_aberturas(con, aberturas) -> dict:
    cont = {a: 0 for a in aberturas}
    marcas = ','.join('?' * len(PRONTOS))
    for (ab,) in con.execute(
            f'SELECT COALESCE(e.abertura, t.abertura) FROM episodes e LEFT JOIN topics t USING(pauta_id) '
            f'WHERE e.state IN ({marcas})', PRONTOS):
        if ab in cont:
            cont[ab] += 1
    return cont


def abertura_do_teste(con, padrao: str, aberturas, semente: str = '') -> str:
    """Tipo de gancho do próximo episódio.

    Fase 1 (exploração): enquanto algum tipo tiver menos de 2 longos medidos em D+7, vai o tipo menos usado
    entre os episódios prontos; no empate, o padrão da pauta.
    Fase 2 (bandido): sorteio de Thompson sobre a fração assistida (aprendizado.escolher), reproduzível pela
    semente (o id do episódio).
    """
    try:
        from . import aprendizado
        d = aprendizado.escolher(con, 'abertura', list(aberturas), aprendizado.fracao_assistida, semente or padrao)
        if d.get('escolha'):
            return d['escolha']
    except Exception:   # noqa: BLE001  (sem base de métricas ainda: segue a exploração)
        pass
    cont = contagem_aberturas(con, aberturas)
    menor = min(cont.values())
    if cont.get(padrao) == menor:
        return padrao
    return next(a for a in aberturas if cont[a] == menor)


def resumo_t3(con, calendario: list) -> list:
    """Retenção aos 30 s (D+7) por tipo de gancho. calendario = docs/calendario_lancamento.json."""
    por_ep = {c['episodio']: c.get('youtube_video_id') for c in calendario}
    grupos = {}
    for ep, ab in con.execute('SELECT e.episode_id, COALESCE(e.abertura, t.abertura) FROM episodes e '
                              'LEFT JOIN topics t USING(pauta_id)'):
        vid = por_ep.get(ep)
        if not vid:
            continue
        try:
            r = con.execute("SELECT dados FROM metricas_video WHERE video_id=? AND marco='D+7'", (vid,)).fetchone()
        except Exception:   # noqa: BLE001  (tabela de métricas ainda não criada)
            r = None
        pct = json.loads(r[0]).get('averageViewPercentage') if r else None
        if pct not in (None, ''):
            grupos.setdefault(ab, []).append(float(pct) / 100)
    n = sum(len(v) for v in grupos.values())
    L = [f'- T3 (gancho): {n} de 12 longos com D+7.']
    for ab, v in sorted(grupos.items()):
        L.append(f'  - {ab}: {len(v)} vídeo(s), assistiram em média {100 * sum(v) / len(v):.0f}% do vídeo')
    return L
