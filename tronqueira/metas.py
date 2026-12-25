"""A montagem viva e a abertura sem rodeio (22/12/2026) funcionaram? Compara, todo relatório semanal, os vídeos novos com
os antigos no mesmo ponto da vida (D+7). Metas em docs/EVOLUCAO_2026-12-22.md."""
import json
from statistics import median

from .metricas import ponto_da_curva

PRIMEIRO_EPISODIO = 34            # o EP-0034 foi o primeiro com a montagem nova
META_LONGO_60S, AMOSTRA_LONGOS = 0.55, 10
AMOSTRA_IG = 20                  # a meta do Instagram é passar a mediana dos vídeos antigos na mesma leitura


def _numero(ep) -> int:
    try:
        return int(str(ep).split('-')[1])
    except (IndexError, ValueError):
        return 0


def longos(con) -> dict:
    """{'antes': [fração aos 60 s], 'depois': [...]}"""
    saida = {'antes': [], 'depois': []}
    for ep, dur, dados in con.execute("""SELECT c.episodio, v.duracao_s, m.dados FROM metricas_video m
            JOIN videos_canal v ON v.video_id = m.video_id JOIN caracteristicas c ON c.video_id = m.video_id
            WHERE m.marco = 'D+7' AND v.short = 0"""):
        p = ponto_da_curva(json.loads(dados).get('curva_retencao') or [], dur, 60)
        if p is not None:
            saida['depois' if _numero(ep) >= PRIMEIRO_EPISODIO else 'antes'].append(p)
    return saida


def instagram(con) -> dict:
    """Tempo médio assistido (s) da última leitura de cada Reel."""
    saida, vistos = {'antes': [], 'depois': []}, set()
    for post, ep, dados in con.execute("""SELECT post_id, episodio, dados FROM metricas_redes
            WHERE plataforma = 'instagram' ORDER BY dia DESC"""):
        if post in vistos:
            continue
        d = json.loads(dados or '{}')
        s = next((d[k] for k in ('tempo_medio_s', 'tempo_medio', 'avg_watch_time') if d.get(k) is not None), None)
        if s is None or not ep:
            continue
        vistos.add(post)
        saida['depois' if _numero(ep) >= PRIMEIRO_EPISODIO else 'antes'].append(float(s))
    return saida


def _linha(nome, d, meta, amostra, fmt) -> str:
    antes = fmt(median(d['antes'])) if d['antes'] else 'sem dado'
    if not d['depois']:
        return f'- **{nome}:** antes {antes}; nenhum vídeo novo completou 7 dias. Meta: {fmt(meta)}.'
    m, n = median(d['depois']), len(d['depois'])
    if n < amostra:
        veredito = f'cedo para concluir ({n} de {amostra})'
    else:
        veredito = '**meta batida**' if m >= meta else '**meta não batida**: testar diálogo com vozes de personagens'
    return f'- **{nome}:** antes {antes}, agora {fmt(m)}; {veredito}. Meta: {fmt(meta)}.'


def resumo(con) -> list:
    ig = instagram(con)
    return [_linha('Longos, público aos 60 s', longos(con), META_LONGO_60S, AMOSTRA_LONGOS, lambda x: f'{100 * x:.0f}%'),
            _linha('Reels, tempo médio no Instagram', ig, median(ig['antes']) if ig['antes'] else 0, AMOSTRA_IG,
                   lambda x: f'{x:.1f} s'.replace('.', ','))]
