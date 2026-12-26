"""Mostra o que agendar no TikTok e no Threads, sem repetir. Só lê; quem agenda é a sessão, pelo vidIQ.

    fila_redes.py --banco /tmp/estado/tronqueira.db --vidiq vidiq.json --inicio AAAA-MM-DD [--dias 7] [--legendas]

vidiq.json: o que o vidiq_social_post_list devolve (lista "destinations") desde 14/12/2026 até 30 dias à frente; se vier
nextCursor, busque as páginas seguintes e junte. Leitura velha, filtrada ou incompleta é recusada: seria agendar às cegas.
Antes, grave os recibos dela: conciliar_entregas.py --banco ... --vidiq vidiq.json.
--legendas: acrescenta a legenda pronta, com as hashtags do longo (lê o release pelo gh).
Saída: fila (cada item com id único por corte e rede), retidos (conferir antes), faltando (não couberam) e
nao_reconhecidos (post da rede que não casa com corte nenhum: para a fila daquela rede)."""
import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import cotas, fila_redes as F  # noqa: E402

PLANO_VALE = timedelta(days=3)


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--vidiq', required=True)
    a.add_argument('--plano', default=str(RAIZ / 'data' / 'plano_shorts.json'))
    a.add_argument('--inicio', required=True)
    a.add_argument('--conferidos', default=str(RAIZ / 'data' / 'fila_conferidos.json'))
    a.add_argument('--dias', type=int, default=7)
    a.add_argument('--agora', help='ISO; só para teste')
    a.add_argument('--legendas', action='store_true')
    args = a.parse_args()
    agora = datetime.fromisoformat(args.agora) if args.agora else datetime.now(cotas.FUSO)
    if not Path(args.banco).is_file():
        raise SystemExit('banco de estado não encontrado: baixe com scripts/estado.sh')
    bruto = json.loads(Path(args.plano).read_text(encoding='utf-8'))
    plano = F.ler_plano(args.plano)
    avisos = []
    feito = bruto.get('gerado_em') if isinstance(bruto, dict) else None
    if not feito or agora - datetime.fromisoformat(feito) > PLANO_VALE:
        avisos.append(f'plano dos Shorts antigo ou sem data ({feito}): confira se o motor está gravando')
    con = sqlite3.connect(f'file:{Path(args.banco).resolve()}?mode=ro', uri=True)
    ini = date.fromisoformat(args.inicio)
    tem = con.execute("SELECT 1 FROM sqlite_master WHERE name='entregas_redes'").fetchone()
    ultimo = con.execute("SELECT max(conferido_em) FROM entregas_redes WHERE metricool_id LIKE 'vidiq:%'").fetchone()[0] if tem else None
    conferidos = json.loads(Path(args.conferidos).read_text(encoding='utf-8')) if Path(args.conferidos).exists() else {}
    try:
        posts = F.ler_destinos(args.vidiq, ini, ini + timedelta(days=args.dias - 1), ultimo)
        estados, ocupadas, estranhos = F.situacao_por_corte(con, plano, posts, agora, conferidos)
    except (OSError, ValueError) as e:
        raise SystemExit(f'fila não montada: {e}')
    r = F.montar(plano, estados, ocupadas, ini, args.dias, agora, estranhos)
    if args.legendas:
        from publicar_reels import hashtags_do_longo, legenda
        tags = {}
        for i in r['fila']:
            if i['episodio'] not in tags:
                tags[i['episodio']] = hashtags_do_longo(i['episodio'])
            i['legenda'] = legenda(i, tags[i['episodio']])
    print(json.dumps({**r, 'avisos': avisos}, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
