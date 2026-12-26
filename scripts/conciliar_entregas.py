"""Confere, rede por rede, se os posts saíram de fato (auditoria S10-03, S10-19).

    conciliar_entregas.py --banco estado/tronqueira.db --arquivo posts.json [--redes dados.json]
                          [--vidiq vidiq.json] [--desde AAAA-MM-DD] [--ate AAAA-MM-DD]

posts.json: o que o getScheduledPosts do Metricool devolve para o período (lista "data"), inteira ou na forma
compacta de tronqueira.entregas.compactar. Grava um recibo por post e rede em entregas_redes, escreve
entregas.json e problemas.json e imprime o resumo. Itens do registro da distribuição que o Metricool não devolveu
entram como "sumiu".

Instagram e Facebook pelo Windsor não passam pelo Metricool: a agenda dos cortes é comparada com --redes, a lista da
coleta das redes (a mesma do importar_redes.py). Sem --redes, vale /tmp/dados.json se foi gravado nas últimas 6 horas,
que é o que a rotina do canal deixa antes deste passo."""
import argparse
import json
import sqlite3
import sys
import time as relogio
from datetime import datetime, time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import entregas as E  # noqa: E402

COLETA = Path('/tmp/dados.json')
COLETA_VALE_S = 6 * 3600
DIAS = 4   # intervalo máximo entre duas execuções da rotina (quarta e domingo)


def coleta_das_redes(caminho: str | None) -> list | None:
    if caminho:
        return json.loads(Path(caminho).read_text(encoding='utf-8'))
    if COLETA.exists() and relogio.time() - COLETA.stat().st_mtime < COLETA_VALE_S:
        return json.loads(COLETA.read_text(encoding='utf-8'))
    return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--arquivo', help='posts do Metricool; pode faltar quando há --vidiq')
    a.add_argument('--redes', help='lista da coleta das redes; padrão: /tmp/dados.json recente')
    a.add_argument('--vidiq', help='lista do vidiq_social_post_list: recibos do TikTok e do Threads')
    a.add_argument('--agenda', default=str(RAIZ / 'data' / 'agenda_shorts_manual.json'))
    a.add_argument('--desde', help=f'primeiro dia conferido (Brasília); padrão: {DIAS} dias atrás')
    a.add_argument('--ate', help='último dia conferido (Brasília); padrão: hoje')
    a.add_argument('--agora', help='ISO; só para teste')
    args = a.parse_args()
    agora = datetime.fromisoformat(args.agora).astimezone(E.FUSO) if args.agora else E.agora_utc()
    from datetime import date, timedelta
    d0 = date.fromisoformat(args.desde) if args.desde else agora.date() - timedelta(days=DIAS)
    d1 = date.fromisoformat(args.ate) if args.ate else agora.date()
    desde = datetime.combine(d0, time(0, 0), tzinfo=E.FUSO)
    ate = datetime.combine(d1, time(23, 59), tzinfo=E.FUSO)
    if not args.arquivo and not args.vidiq:
        a.error('informe --arquivo, --vidiq ou os dois')
    dados = json.loads(Path(args.arquivo).read_text(encoding='utf-8')) if args.arquivo else []
    posts = dados.get('data', dados) if isinstance(dados, dict) else dados
    if not isinstance(posts, list):
        raise SystemExit('o JSON precisa ser a lista de posts do Metricool')
    dist = E.registro_da_distribuicao(RAIZ / 'docs' / 'registros' / 'distribuicao.md')
    recibos = E.conciliar(posts, agora, dist, desde, ate) if args.arquivo else []
    redes = coleta_das_redes(args.redes)
    if redes is None:
        avisos = ['AVISO: Instagram e Facebook pelo Windsor NÃO CONFERIDOS: sem a coleta das redes (--redes)']
    else:
        agenda = json.loads(Path(args.agenda).read_text(encoding='utf-8'))
        pela_agenda, avisos = E.conciliar_agenda(agenda, redes, agora, desde, ate, recibos)
        recibos += pela_agenda
    if args.vidiq:
        from tronqueira import fila_redes
        recibos += E.conciliar_vidiq(fila_redes.ler_destinos(args.vidiq), fila_redes.ler_plano(RAIZ / 'data' / 'plano_shorts.json'), agora)
    con = sqlite3.connect(args.banco)
    n = E.gravar(con, recibos, agora)
    Path('entregas.json').write_text(json.dumps(recibos, ensure_ascii=False, indent=1), encoding='utf-8')
    probs = E.problemas(recibos)
    Path('problemas.json').write_text(json.dumps(probs, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{len(recibos)} recibos ({n} gravados) de {d0} a {d1}; {len(probs)} problemas')
    print(E.resumo(recibos))
    for aviso in avisos:
        print(aviso)


if __name__ == '__main__':
    main()
