"""Porteiro do Metricool: rode ANTES de qualquer createScheduledPost ou updateScheduledPost. Só faz conta, não chama rede.

    cota_metricool.py --posts posts.json --lido-de 2026-12-31 --lido-ate 2027-01-31 --para 2027-01-02T20:30 --quantos 1

posts.json: o que o getScheduledPosts devolve para o MÊS INTEIRO de --para, da véspera do dia 1º ao último dia (lista "data").
--lido-de e --lido-ate: as datas usadas nessa leitura; se não cobrem o mês de --para, a resposta é não.
--quantos: um por rede (o mesmo post em TikTok e Threads conta 2).
Sai com 0 se cabe e com 3 se não cabe. Com 3, não agende: a peça fica na fila e espera a data de "reabre_em". Agendar
mesmo assim só gera erro na hora e e-mail de limite. Não há opção para forçar."""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import cotas  # noqa: E402

VALE_S = 3600      # leitura mais velha que isso não diz mais o que está na fila


def ler(caminho: str) -> tuple:
    """(posts ou None, problema). Arquivo ausente, velho ou fora do formato nunca vira "cabe"."""
    p = Path(caminho)
    try:
        if time.time() - p.stat().st_mtime > VALE_S:
            return None, 'leitura com mais de 1 hora'
        dados = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        return None, f'{type(e).__name__}: {e}'
    posts = dados.get('data') if isinstance(dados, dict) else dados
    if not isinstance(posts, list) or not all(isinstance(x, dict) for x in posts):
        return None, 'o arquivo não é a lista de posts do getScheduledPosts'
    return posts, None


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument('--posts', required=True)
    a.add_argument('--lido-de', required=True, type=date.fromisoformat)
    a.add_argument('--lido-ate', required=True, type=date.fromisoformat)
    a.add_argument('--para', required=True, help='quando o post sairia (ISO; sem fuso = Brasília)')
    a.add_argument('--quantos', type=int, default=1)
    args = a.parse_args()
    para = datetime.fromisoformat(args.para)
    para = para.replace(tzinfo=cotas.FUSO) if para.tzinfo is None else para
    posts, problema = ler(args.posts)
    meses = sorted(cotas.meses_possiveis(para))
    precisa_de = date.fromisoformat(f'{meses[0]}-01') - timedelta(days=1)
    precisa_ate = cotas.virada(meses[-1]).date() - timedelta(days=1)
    if args.lido_de > precisa_de or args.lido_ate < precisa_ate:
        posts, problema = None, f'leia de {precisa_de} a {precisa_ate}; a leitura foi de {args.lido_de} a {args.lido_ate}'
    elif posts and not any((t := cotas._quando(p)) and args.lido_de <= t.date() <= args.lido_ate for p in posts):
        posts, problema = None, 'nenhum post do arquivo está no período declarado: arquivo trocado?'
    r = cotas.avaliar(posts, para, args.quantos)
    if problema:
        r['motivo'] += f' ({problema})'
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r['permitido'] else 3


if __name__ == '__main__':
    sys.exit(main())
