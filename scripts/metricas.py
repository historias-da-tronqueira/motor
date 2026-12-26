"""P9: grava as fotografias D+1/D+7/D+28 e, com --relatorio, abre a issue do relatório semanal."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys

from datetime import date, timedelta
from pathlib import Path
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import metricas, youtube  # noqa: E402


def gasto_producao(con, hoje: date) -> int:
    """Gasto do canal no mês corrente, pelo livro-caixa (sem os projetos com teto à parte, como o livro)."""
    from tronqueira import livro_caixa
    antigo = con.row_factory
    con.row_factory = sqlite3.Row
    try:
        return livro_caixa.gasto_centavos(con, hoje.replace(day=1).isoformat())
    except sqlite3.OperationalError:
        return 0
    finally:
        con.row_factory = antigo


def relatorio_origem_cortes(con, tk, hoje, get=youtube.get):
    """Coorte semanal de longos que atingiram D+7, mais dois dias de atraso do Analytics."""
    ate = hoje - timedelta(days=9)
    de = ate - timedelta(days=6)
    longos = con.execute("""SELECT video_id, substr(publicado_em,1,10) FROM videos_canal
                            WHERE short=0 AND substr(publicado_em,1,10) BETWEEN ? AND ?
                            ORDER BY publicado_em, video_id""", (de.isoformat(), ate.isoformat())).fetchall()
    cortes = {r[0] for r in con.execute(
        "SELECT video_id FROM videos_canal WHERE short=1 AND lower(trim(titulo)) LIKE '%#shorts'")}
    linhas = ['', '## T2 · origens identificáveis dos longos em D+7', '',
              f'Coorte publicada de {de} a {ate}. Até 25 origens RELATED_VIDEO por longo. '
              'Só entram IDs de cortes conhecidos do canal. A cobertura é parcial.']
    if not longos:
        return '\n'.join(linhas + ['Nenhum longo elegível nesta coorte.'])
    for vid, inicio in longos:
        fim = date.fromisoformat(inicio) + timedelta(days=7)
        params = {'ids': 'channel==MINE', 'startDate': inicio, 'endDate': fim.isoformat(),
                  'metrics': 'views', 'dimensions': 'insightTrafficSourceDetail',
                  'filters': f'video=={vid};insightTrafficSourceType==RELATED_VIDEO',
                  'sort': '-views', 'maxResults': 25}
        try:
            dados = get(youtube.ANALYTICS, params, tk)
        except (URLError, TimeoutError):
            linhas.append(f'- {vid}: consulta indisponível.')
            continue
        origens = [(origem, views) for origem, views in dados.get('rows', []) if origem in cortes]
        if origens:
            for origem, views in origens:
                linhas.append(f'- {origem} → {vid}: {views} visualizações atribuídas.')
        else:
            linhas.append(f'- {vid}: nenhum corte próprio identificado entre as origens retornadas.')
    return '\n'.join(linhas)


SITE = 'historias-da-tronqueira.github.io'


def relatorio_site(con, tk, hoje, get=youtube.get):
    """T3: quanto o site e os outros endereços externos levam ao canal (origem EXT_URL do YouTube Analytics).
    O site não tem contador próprio (política: sem cookies nem rastreamento); esta é a medida do que importa:
    visualizações no YouTube que chegaram por um link do site."""
    fim = hoje - timedelta(days=2)               # o Analytics atrasa cerca de dois dias
    ini = fim - timedelta(days=6)
    linhas = ['', '## T3 · sites externos que trouxeram visualizações', '',
              f'Semana de {ini} a {fim}. Origem "site externo" do YouTube Analytics, até 10 endereços.']
    params = {'ids': 'channel==MINE', 'startDate': ini.isoformat(), 'endDate': fim.isoformat(),
              'metrics': 'views,estimatedMinutesWatched', 'dimensions': 'insightTrafficSourceDetail',
              'filters': 'insightTrafficSourceType==EXT_URL', 'sort': '-views', 'maxResults': 10}
    try:
        rows = get(youtube.ANALYTICS, params, tk).get('rows', [])
    except (URLError, TimeoutError):
        return '\n'.join(linhas + ['Consulta indisponível.'])
    if not rows:
        return '\n'.join(linhas + ['Nenhuma visualização vinda de site externo na semana.'])
    do_site = sum(r[1] for r in rows if SITE in str(r[0]))
    linhas.append(f'**Pelo site do canal: {do_site} visualizações.**')
    linhas += [f'- {origem}: {views} visualizações, {minutos} min' for origem, views, minutos in rows]
    return '\n'.join(linhas)


T6_INICIO = '2027-01-04'          # primeiro dia em que o curto e o formato atual dividem as vagas
T6_CURTO_MAX_S = 46


def relatorio_duracao(con) -> str:
    """T6: Shorts de 30 a 45 s contra os de 61 a 90 s, publicados no mesmo período, na fotografia D+7."""
    from statistics import median
    linhas = ['', '## T6 · duração dos Shorts, em D+7', '']
    grupos = {'30 a 45 s': [], 'formato atual': []}
    for dur, dados in con.execute("""SELECT v.duracao_s, m.dados FROM videos_canal v
                                     JOIN metricas_video m ON m.video_id = v.video_id AND m.marco = 'D+7'
                                     WHERE v.short = 1 AND substr(v.publicado_em,1,10) >= ?""", (T6_INICIO,)):
        d = json.loads(dados)
        if d.get('views') is not None:
            grupos['30 a 45 s' if dur <= T6_CURTO_MAX_S else 'formato atual'].append(d)
    if not any(grupos.values()):
        return '\n'.join(linhas + [f'Sem Shorts medidos desde {T6_INICIO}.'])
    for nome, g in grupos.items():
        if not g:
            linhas.append(f'- {nome}: nenhum medido.')
            continue
        vistos = [d['averageViewPercentage'] for d in g if d.get('averageViewPercentage') is not None]
        linhas.append(f"- {nome}: {len(g)} Shorts, mediana de {median(d['views'] for d in g):g} views"
                      + (f', {median(vistos):.0f}% assistido' if vistos else '')
                      + f", {sum(d.get('subscribersGained') or 0 for d in g)} inscritos.")
    linhas.append('Decisão com 10 medidos em cada grupo.')
    return '\n'.join(linhas)


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--relatorio', action='store_true')
    args = a.parse_args()
    Path(args.banco).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(args.banco)
    tk = youtube.token_do_canal()
    hoje = date.today()
    feitas = metricas.coletar(con, tk, hoje)
    print('FOTOGRAFIAS', feitas, flush=True)
    if args.relatorio:
        md = metricas.relatorio_semanal(con, tk, hoje, gasto_centavos=gasto_producao(con, hoje))
        md += relatorio_origem_cortes(con, tk, hoje) + '\n'
        md += relatorio_site(con, tk, hoje) + '\n'
        md += relatorio_duracao(con) + '\n'
        Path('relatorio_semanal.md').write_text(md, encoding='utf-8')
        from tronqueira.config import registrar
        registrar(md, 'relatório semanal: só na issue do repositório dos dados')
        if os.environ.get('GH_TOKEN'):
            from tronqueira.config import repo_dados
            subprocess.run(['gh', 'issue', 'create', '-R', repo_dados(), '--title', f'Relatório semanal {hoje.isoformat()}',
                            '--body-file', 'relatorio_semanal.md'], check=True)


if __name__ == '__main__':
    main()
