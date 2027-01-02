"""Vigia das redes: post só conta como entregue quando alguém vê (01/01/2027).

De 21/12 a 01/01 o Facebook devolveu ID, link e "público" para 36 vídeos que ninguém via. A conferência olhava o ID e
dava tudo por entregue. Este alarme olha o resultado e abre uma issue quando uma rede:
- tem os 3 últimos posts com mais de 24 h em zero (views no Facebook e no TikTok; curtidas no Instagram, que não libera
  views para o nosso token);
- passou 40 h sem post novo (só Facebook e Instagram, que têm duas vagas por dia e são lidos na hora);
- tem menos de 4 dias de posts agendados (TikTok e Threads, que dependem de alguém agendar).
Leitura que falhou ou que está velha vira "sem leitura" na issue depois de 3 dias, e nunca vira zero.
Só lê. A issue fecha sozinha quando tudo volta."""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

TITULO = 'Alarme: rede publicando sem ninguém ver'
SEGUIDOS, MATURA = 3, timedelta(hours=24)
PARADA, ESTOQUE, VELHA = timedelta(hours=40), timedelta(days=4), timedelta(days=3)


def _data(t: str) -> datetime:
    t = t.replace('Z', '+00:00')
    if len(t) > 5 and t[-5] in '+-' and t[-3] != ':':      # a Meta manda +0000
        t = t[:-2] + ':' + t[-2:]
    d = datetime.fromisoformat(t)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def do_banco(con, rede: str) -> tuple:
    """([{quando, valor, texto}], dia da última fotografia). Uma linha por post, a fotografia mais nova."""
    linhas = con.execute("""SELECT post_id, max(dia), publicado_em, texto, dados FROM metricas_redes
                            WHERE plataforma = ? GROUP BY post_id""", (rede,)).fetchall()
    posts = []
    for _, dia, quando, texto, dados in linhas:
        v = json.loads(dados).get('views')
        if quando and v is not None:
            posts.append({'quando': _data(quando), 'valor': v, 'texto': (texto or '')[:60], 'lido': dia})
    return posts, max((l[1] for l in linhas), default=None)


def do_instagram(cfg: dict, http) -> list:
    from tronqueira import meta
    r = meta._json(http.get(f"{meta.GRAPH}/{cfg['META_IG_ID']}/media", timeout=60, params={
        'fields': 'id,caption,timestamp,like_count', 'limit': 12, 'access_token': cfg['META_PAGE_TOKEN']}))
    return [{'quando': _data(m['timestamp']), 'valor': m['like_count'], 'texto': (m.get('caption') or '')[:60]}
            for m in r.get('data', []) if m.get('like_count') is not None]


def avaliar(rede: str, posts: list, agora: datetime, medida: str = 'views', vigiar_parada: bool = False) -> list:
    """Problemas da rede, em frases. `lido` é o dia da fotografia: post fotografado antes de 24 h não conta."""
    ordem = sorted(posts, key=lambda p: p['quando'], reverse=True)
    maduros = []
    for p in ordem:
        lido = agora if not p.get('lido') else _data(p['lido'] + 'T11:00:00+00:00')
        if lido - p['quando'] >= MATURA:
            maduros.append(p)
    fora = []
    ultimos = maduros[:SEGUIDOS]
    if len(ultimos) == SEGUIDOS and not any(p['valor'] for p in ultimos):
        fora.append(f"**{rede}**: os {SEGUIDOS} últimos posts com mais de 24 h têm zero {medida}. "
                    + '; '.join(f"{p['quando']:%d/%m} {p['texto']}" for p in ultimos))
    if vigiar_parada and ordem and agora - ordem[0]['quando'] > PARADA:
        fora.append(f"**{rede}**: nenhum post novo desde {ordem[0]['quando'].astimezone(timezone(timedelta(hours=-3))):%d/%m %Hh%M}.")
    return fora


def estoque(con, agora: datetime) -> list:
    """TikTok e Threads só saem se alguém agendar: avisa antes de a fila acabar."""
    fora = []
    try:
        linhas = dict(con.execute("""SELECT rede, max(agendado_para) FROM entregas_redes WHERE metricool_id LIKE 'vidiq:%'
                                     AND situacao = 'pendente' GROUP BY rede""").fetchall())
    except sqlite3.OperationalError:
        return fora
    for rede in ('tiktok', 'threads'):
        fim = linhas.get(rede)
        if not fim or _data(fim) - agora < ESTOQUE:
            ate = f'até {_data(fim):%d/%m}' if fim else 'para nenhum dia'
            fora.append(f'**{rede}**: posts agendados só {ate}. Agendar mais pelo vidIQ (scripts/fila_redes.py).')
    return fora


def tudo(con, agora: datetime, instagram=None) -> list:
    """instagram: lista de posts, ou None se a leitura falhou."""
    problemas = []
    for rede in ('facebook', 'tiktok'):
        posts, dia = do_banco(con, rede)
        if not dia or agora - _data(dia + 'T11:00:00+00:00') > VELHA:
            problemas.append(f"**{rede}**: sem leitura desde {dia or 'sempre'}; não dá para saber se alguém vê.")
            continue
        problemas += avaliar(rede, posts, agora, vigiar_parada=rede == 'facebook')
    if instagram is None:
        problemas.append('**instagram**: a leitura falhou hoje.')
    else:
        problemas += avaliar('instagram', instagram, agora, 'curtidas', vigiar_parada=True)
    return problemas + estoque(con, agora)


def main():
    import alarme_shorts
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--sem-issue', action='store_true')
    args = a.parse_args()
    cfg = {k: os.environ.get(k, '') for k in ('META_PAGE_TOKEN', 'META_IG_ID')}
    ig = None
    if all(cfg.values()):
        try:
            import requests
            ig = do_instagram(cfg, requests)
        except Exception as e:   # noqa: BLE001  (o endereço do erro traz o token)
            print('instagram: leitura falhou:', type(e).__name__)
    p = tudo(sqlite3.connect(args.banco), datetime.now(timezone.utc), ig)
    from tronqueira.config import registrar
    corpo = '\n'.join(['O que a vigia encontrou hoje:', ''] + [f'- {x}' for x in p]) if p else 'Todas as redes com gente vendo.'
    registrar(corpo, f'vigia das redes: {len(p)} problema(s); detalhes só na issue do repositório dos dados')
    if not args.sem_issue:
        alarme_shorts.TITULO = TITULO
        print('issue:', alarme_shorts.issue(bool(p), corpo))


if __name__ == '__main__':
    main()
