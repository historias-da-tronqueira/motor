"""Alarme de queda dos Shorts (proposta 1 da revisão de 26/12/2026, autorizada pelo titular).

Compara a mediana de views no primeiro dia (fotografia D+1) dos últimos 6 Shorts com a referência: a melhor mediana
de 20 Shorts seguidos entre os 60 anteriores. A referência é a melhor janela, e não a última, porque numa queda longa
os Shorts fracos entrariam na conta e o alarme se fecharia sozinho, sem recuperação nenhuma.

Queda de 60% ou mais abre uma issue, com a origem do tráfego dos dois grupos: se a fatia do feed dos Shorts sumiu, o
problema é distribuição; se ficou igual, é o conteúdo que não segura. A issue fecha quando a mediana volta.
Só lê o banco e o YouTube Analytics. Não publica nem muda vídeo."""
import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import youtube  # noqa: E402
from tronqueira.metricas import dia_analytics  # noqa: E402

TITULO = 'Alarme: queda nas views dos Shorts'
RECENTES, REFERENCIA, HISTORICO = 6, 20, 60
QUEDA = 0.60


def shorts_medidos(con) -> list:
    """Shorts com D+1 já fotografado, do mais antigo ao mais novo. Fotografia sem linhas (dado ausente) não conta."""
    linhas = con.execute("""SELECT v.video_id, v.publicado_em, v.titulo, m.dados FROM videos_canal v
                            JOIN metricas_video m ON m.video_id = v.video_id AND m.marco = 'D+1'
                            WHERE v.short = 1 ORDER BY v.publicado_em, v.video_id""").fetchall()
    saida = []
    for vid, quando, titulo, dados in linhas:
        views = json.loads(dados).get('views')
        if views is not None:
            saida.append({'id': vid, 'quando': quando, 'titulo': titulo, 'views': views})
    return saida


def avaliar(medidos: list) -> dict | None:
    """None: ainda não há Shorts bastantes para comparar."""
    if len(medidos) < RECENTES + REFERENCIA:
        return None
    novos, antes = medidos[-RECENTES:], medidos[:-RECENTES][-HISTORICO:]
    janelas = [antes[i:i + REFERENCIA] for i in range(len(antes) - REFERENCIA + 1)]
    base = max(janelas, key=lambda j: median(x['views'] for x in j))
    agora, ref = median(x['views'] for x in novos), median(x['views'] for x in base)
    queda = 1 - agora / ref if ref else 0.0
    return {'novos': novos, 'base': base, 'mediana': agora, 'referencia': ref, 'queda': queda, 'avisar': queda >= QUEDA}


def origens(tk, grupo: list, get=youtube.get) -> dict:
    """Fatia das views por origem, da publicação do primeiro até o dia seguinte ao último do grupo."""
    ini = min(dia_analytics(x['quando']) for x in grupo)
    fim = max(dia_analytics(x['quando']) for x in grupo) + timedelta(days=1)
    r = get(youtube.ANALYTICS, {'ids': 'channel==MINE', 'startDate': ini.isoformat(), 'endDate': fim.isoformat(),
                                'metrics': 'views', 'dimensions': 'insightTrafficSourceType',
                                'filters': 'video==' + ','.join(x['id'] for x in grupo), 'sort': '-views'}, tk)
    linhas = r.get('rows') or []
    total = sum(v for _, v in linhas)
    return {o: v / total for o, v in linhas} if total else {}


def _pct(x: float) -> str:
    return f'{100 * x:.0f}%'


def texto(r: dict, antes: dict | None = None, agora: dict | None = None) -> str:
    linhas = [f"Mediana de views no primeiro dia: **{r['mediana']:g}** nos últimos {RECENTES} Shorts, contra "
              f"**{r['referencia']:g}** na referência ({REFERENCIA} Shorts seguidos). Queda de {_pct(r['queda'])}.", '']
    linhas += [f"- {x['quando'][:10]} `{x['id']}` {x['views']} views: {x['titulo']}" for x in r['novos']]
    if antes and agora:
        linhas += ['', 'Origem das views (referência → agora):', '']
        linhas += [f'- {o}: {_pct(antes.get(o, 0))} → {_pct(agora.get(o, 0))}'
                   for o in sorted(set(antes) | set(agora), key=lambda o: -max(antes.get(o, 0), agora.get(o, 0)))][:8]
        linhas += ['', '`SHORTS` é o feed. Se a fatia dele encolheu, o YouTube distribuiu menos; se não, o vídeo não segurou.']
    else:
        linhas += ['', 'Origem das views: indisponível nesta leitura.']
    return '\n'.join(linhas)


def _gh(*args):
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True, text=True).stdout


def issue(avisar: bool, corpo: str, gh=_gh) -> str | None:
    from tronqueira.config import repo_dados
    repo = repo_dados()
    abertas = [i for i in json.loads(gh(f'repos/{repo}/issues?state=open&per_page=100') or '[]')
               if i.get('title') == TITULO and 'pull_request' not in i]
    if avisar and not abertas:
        gh(f'repos/{repo}/issues', '-f', f'title={TITULO}', '-f', f'body={corpo}')
        return 'aberta'
    if not avisar and abertas:
        for i in abertas:
            gh(f"repos/{repo}/issues/{i['number']}/comments", '-f', f'body=As views voltaram.\n\n{corpo}')
            gh('-X', 'PATCH', f"repos/{repo}/issues/{i['number']}", '-f', 'state=closed')
        return 'fechada'
    return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--sem-issue', action='store_true')
    args = a.parse_args()
    r = avaliar(shorts_medidos(sqlite3.connect(args.banco)))
    if r is None:
        print('Shorts medidos de menos para comparar')
        return
    antes = agora = None
    if r['avisar'] and not args.sem_issue:
        try:
            tk = youtube.token_do_canal()
            antes, agora = origens(tk, r['base']), origens(tk, r['novos'])
        except Exception as e:   # noqa: BLE001  (sem a origem, o aviso da queda sai do mesmo jeito)
            print('origem do tráfego indisponível:', str(e)[:200])
    from tronqueira.config import registrar
    corpo = texto(r, antes, agora)
    registrar(corpo, f"queda dos Shorts: {_pct(r['queda'])}; detalhes só na issue do repositório dos dados")
    if not args.sem_issue:
        print('issue:', issue(r['avisar'], corpo))


if __name__ == '__main__':
    main()
