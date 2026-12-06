"""Confere, rede por rede, se os posts agendados no Metricool saíram de fato (auditoria S10-03, S10-19).

    conciliar_entregas.py --banco estado/tronqueira.db --arquivo posts.json [--desde AAAA-MM-DD] [--ate AAAA-MM-DD]

posts.json: o que o getScheduledPosts do Metricool devolve para o período (lista "data"), inteira ou na forma
compacta de tronqueira.entregas.compactar. Grava um recibo por post e rede em entregas_redes, escreve
entregas.json e problemas.json e imprime o resumo. Itens do registro da distribuição que o Metricool não devolveu
entram como "sumiu"."""
import argparse
import json
import sqlite3
import sys
from datetime import datetime, time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import entregas as E  # noqa: E402


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--arquivo', required=True)
    a.add_argument('--desde', help='primeiro dia conferido (Brasília); padrão: ontem')
    a.add_argument('--ate', help='último dia conferido (Brasília); padrão: hoje')
    a.add_argument('--agora', help='ISO; só para teste')
    args = a.parse_args()
    agora = datetime.fromisoformat(args.agora).astimezone(E.FUSO) if args.agora else E.agora_utc()
    from datetime import date, timedelta
    d0 = date.fromisoformat(args.desde) if args.desde else agora.date() - timedelta(days=1)
    d1 = date.fromisoformat(args.ate) if args.ate else agora.date()
    desde = datetime.combine(d0, time(0, 0), tzinfo=E.FUSO)
    ate = datetime.combine(d1, time(23, 59), tzinfo=E.FUSO)
    dados = json.loads(Path(args.arquivo).read_text(encoding='utf-8'))
    posts = dados.get('data', dados) if isinstance(dados, dict) else dados
    if not isinstance(posts, list):
        raise SystemExit('o JSON precisa ser a lista de posts do Metricool')
    dist = E.registro_da_distribuicao(RAIZ / 'docs' / 'registros' / 'distribuicao.md')
    recibos = E.conciliar(posts, agora, dist, desde, ate)
    con = sqlite3.connect(args.banco)
    n = E.gravar(con, recibos, agora)
    Path('entregas.json').write_text(json.dumps(recibos, ensure_ascii=False, indent=1), encoding='utf-8')
    probs = E.problemas(recibos)
    Path('problemas.json').write_text(json.dumps(probs, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{len(recibos)} recibos ({n} gravados) de {d0} a {d1}; {len(probs)} problemas')
    print(E.resumo(recibos))


if __name__ == '__main__':
    main()
