"""Porteiro do Metricool: hoje a resposta é sempre NÃO. Só faz conta, não chama rede.

    cota_metricool.py --marca 8411726 --para 2027-01-20T20:30 --quantos 1 \\
        --leitura dez.json 2026-12-05 2026-12-31 --leitura jan.json 2027-01-01 2027-01-31

Sai com 3 sempre, e diz por quê:
- QUOTA_BLOCKED: a leitura mostra que a cota do mês acabou; `reabre_em` diz quando ela vira;
- QUOTA_UNKNOWN: não há contador oficial do mês, ou a leitura se contradiz. Não é sinal de vaga.
Não agende e não altere post no Metricool: a peça fica na fila. Não há opção para forçar.

O conector só promete posts agendados e não informa o uso do plano. O número oficial aparece só na tela do planner. Para
este script liberar, é preciso uma via oficial que diga conta, marca, mês, usado e limite, e uma revisão independente.

--leitura ARQUIVO DE ATE: a resposta INTEIRA de um getScheduledPosts dessa marca, pedida no fuso America/Sao_Paulo. Pode
repetir, desde que os períodos se encostem. Juntas, vão do último post de data/metricool_consumo.json (ou da véspera do
dia 1º, o que vier antes) ao último dia do mês de --para.
--quantos: um por rede (o mesmo post em TikTok e Threads conta 2)."""
import argparse
import json
import sys
import time
from datetime import date, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import cotas  # noqa: E402

VALE_S = 3600      # leitura mais velha que isso não diz mais o que está na fila


def ler(caminho: str) -> dict:
    p = Path(caminho)
    if not -60 <= time.time() - p.stat().st_mtime <= VALE_S:
        raise ValueError(f'{p.name}: leitura com mais de 1 hora, ou com data no futuro')
    return json.loads(p.read_text(encoding='utf-8'))


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument('--marca', required=True)
    a.add_argument('--leitura', nargs=3, action='append', required=True, metavar=('ARQUIVO', 'DE', 'ATE'))
    a.add_argument('--consumo', default=str(RAIZ / 'data' / 'metricool_consumo.json'))
    a.add_argument('--para', required=True, help='quando o post sairia (ISO; sem fuso = Brasília)')
    a.add_argument('--quantos', type=int, default=1)
    a.add_argument('--agora', help='ISO; só para teste')
    args = a.parse_args()
    agora = datetime.fromisoformat(args.agora).astimezone(cotas.FUSO) if args.agora else datetime.now(cotas.FUSO)
    para = datetime.fromisoformat(args.para)
    para = para.replace(tzinfo=cotas.FUSO) if para.tzinfo is None else para
    try:
        leituras = [(ler(arq), date.fromisoformat(de), date.fromisoformat(ate)) for arq, de, ate in args.leitura]
        consumo = json.loads(Path(args.consumo).read_text(encoding='utf-8'))
        r = cotas.avaliar(cotas.conferir_leitura(leituras, consumo, args.marca, para, agora), para, args.quantos)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        r = {**cotas.avaliar(None, para), 'motivo': f'leitura recusada: {e}'}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 3


if __name__ == '__main__':
    sys.exit(main())
