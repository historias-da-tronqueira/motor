"""Publica no Facebook e no Instagram o que já venceu no calendário (workflow de hora em hora).

Agenda de cada episódio do calendário (horário de Brasília, igual ao YouTube):
- dia D, 19:00: episódio inteiro na página do Facebook;
- dia D+n: corte n como Reel no Facebook e no Instagram, no horário do corte n do PUBLICAR.md.
Cada item é publicado uma vez (tabela publicacoes_redes no banco de estado). Item vencido há mais de 2 dias não sai
mais sozinho (evita uma rajada se o workflow ficar parado). Sem as credenciais META_* nos secrets, não faz nada.

    publicar_redes.py --banco estado/tronqueira.db --calendario docs/calendario_lancamento.json [--agora ISO]"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import meta, publicacao  # noqa: E402

BRT = timezone(timedelta(hours=-3))   # o Brasil não tem horário de verão desde 2019
JANELA = timedelta(hours=6)   # condições de contorno, seção 9: atraso maior vira reprogramação, não rajada
MAX_TENTATIVAS = 3


def preparar(con):
    con.execute("""CREATE TABLE IF NOT EXISTS publicacoes_redes (episodio TEXT, item TEXT, quando TEXT,
                   status TEXT, id_externo TEXT, erro TEXT, tentativas INTEGER DEFAULT 0, em TEXT,
                   PRIMARY KEY (episodio, item))""")


def agenda(entrada: dict, n_cortes: int) -> list:
    """[(item, quando em UTC)]. item: fb_video, fb_reel_N, ig_reel_N."""
    dia = datetime.strptime(entrada['data'], '%Y-%m-%d')

    def em(base, hhmm):
        h, m = (int(x) for x in hhmm.split(':'))
        return base.replace(hour=h, minute=m, tzinfo=BRT).astimezone(timezone.utc)

    itens = [('fb_video', em(dia, publicacao.HORARIO_LONGO))]
    for n in range(1, n_cortes + 1):
        q = em(dia + timedelta(days=n), publicacao.HORARIO_CORTES[(n - 1) % len(publicacao.HORARIO_CORTES)])
        itens += [(f'fb_reel_{n}', q), (f'ig_reel_{n}', q)]
    return itens


def vencidos(con, ep: str, itens: list, agora: datetime) -> list:
    saida = []
    for item, quando in itens:
        if quando > agora:
            continue
        if agora > quando + JANELA:
            r = con.execute('SELECT status FROM publicacoes_redes WHERE episodio=? AND item=?', (ep, item)).fetchone()
            if not r or r[0] not in ('ok', 'reprogramacao_necessaria', 'resultado_incerto'):
                _registrar(con, ep, item, quando, 'reprogramacao_necessaria',
                           erro=f'passou {JANELA} do horário sem publicar; não sai sozinho')
            continue
        r = con.execute('SELECT status, tentativas FROM publicacoes_redes WHERE episodio=? AND item=?',
                        (ep, item)).fetchone()
        if r and (r[0] in ('ok', 'resultado_incerto', 'reprogramacao_necessaria') or (r[1] or 0) >= MAX_TENTATIVAS):
            continue
        saida.append((item, quando))
    return saida


def _registrar(con, ep, item, quando, status, id_externo=None, erro=None):
    con.execute("""INSERT INTO publicacoes_redes (episodio, item, quando, status, id_externo, erro, tentativas, em)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(episodio, item) DO UPDATE SET status=excluded.status, id_externo=excluded.id_externo,
                   erro=excluded.erro, tentativas=publicacoes_redes.tentativas + excluded.tentativas, em=excluded.em""",
                (ep, item, quando.isoformat(), status, id_externo, erro, 1 if status == 'enviando' else 0,
                 datetime.now(timezone.utc).isoformat()))
    con.commit()


def _baixar(ep: str, nomes: list, pasta: Path) -> None:
    from tronqueira.guarda import GuardaRelease
    g = GuardaRelease(ep)
    rel = g._release() or {}
    for a in rel.get('assets', []):
        if a['name'] in nomes and not (pasta / a['name']).exists():
            g._api('-H', 'Accept: application/octet-stream', f"repos/{g.repo}/releases/assets/{a['id']}",
                   saida=pasta / a['name'])


def _hashtags(descricao: str) -> list:
    ult = descricao.strip().splitlines()[-1] if descricao.strip() else ''
    return [h for h in ult.split() if h.startswith('#')]


def publicar(con, entrada: dict, agora: datetime, envio=meta) -> list:
    ep = entrada['episodio']
    if not vencidos(con, ep, agenda(entrada, 3), agora):   # nada vencido: nem baixa da guarda
        return []
    pasta = Path(tempfile.mkdtemp())
    _baixar(ep, ['metadados.json', 'cortes__cortes.json'], pasta)
    md = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))
    cortes = []
    if (pasta / 'cortes__cortes.json').exists():
        cortes = [c for c in json.loads((pasta / 'cortes__cortes.json').read_text(encoding='utf-8')) if c.get('ok')]
    feitos = []
    for item, quando in vencidos(con, ep, agenda(entrada, len(cortes)), agora):
        r = con.execute('SELECT status FROM publicacoes_redes WHERE episodio=? AND item=?', (ep, item)).fetchone()
        if r and r[0] == 'enviando':
            # a execução anterior caiu no meio do envio: pode ter publicado. Não reenvia às cegas (seção 8).
            _registrar(con, ep, item, quando, 'resultado_incerto', erro='execução anterior interrompida durante o envio')
            feitos.append((ep, item, 'resultado_incerto'))
            continue
        _registrar(con, ep, item, quando, 'enviando')   # intenção gravada antes da chamada externa
        try:
            if item == 'fb_video':
                _baixar(ep, ['video_1080p.mp4'], pasta)
                ident = envio.video_facebook(pasta / 'video_1080p.mp4', md['titulo'], md['descricao'])
            else:
                n = int(item.rsplit('_', 1)[1])
                c = cortes[n - 1]
                nome = 'cortes__' + c['arquivo']
                _baixar(ep, [nome], pasta)
                texto = meta.legenda_corte(c.get('titulo') or md['titulo'], md['titulo'], _hashtags(md['descricao']))
                fn = envio.reel_facebook if item.startswith('fb_') else envio.reel_instagram
                ident = fn(pasta / nome, texto)
            _registrar(con, ep, item, quando, 'ok', id_externo=str(ident))
            feitos.append((ep, item, 'ok'))
        except Exception as e:   # noqa: BLE001  um item com erro não segura os outros
            _registrar(con, ep, item, quando, 'erro', erro=f'{type(e).__name__}: {e}'[:1000])
            feitos.append((ep, item, f'erro: {e}'))
    return feitos


def conferir_contas(http=None):
    """Antes de qualquer escrita: o token lê a página e o Instagram esperados (seção 10, conta remota divergente)."""
    http = meta._http(http)
    tk = os.environ['META_PAGE_TOKEN']
    pg = meta._json(http.get(f"{meta.GRAPH}/{os.environ['META_PAGE_ID']}", timeout=60,
                             params={'fields': 'id,name,instagram_business_account', 'access_token': tk}))
    ig = (pg.get('instagram_business_account') or {}).get('id')
    if pg.get('id') != os.environ['META_PAGE_ID'] or ig != os.environ['META_IG_ID']:
        raise meta.ErroMeta(f"conta divergente: página {pg.get('id')} / Instagram {ig}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--calendario', required=True)
    a.add_argument('--agora')
    args = a.parse_args()
    if not all(os.environ.get(k) for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID', 'META_APP_ID')):
        print('sem credenciais da Meta nos secrets: nada a publicar')
        return
    agora = datetime.fromisoformat(args.agora) if args.agora else datetime.now(timezone.utc)
    con = sqlite3.connect(args.banco)
    preparar(con)
    try:
        conferir_contas()
    except Exception as e:   # noqa: BLE001
        print(f'Meta suspensa: {e}')   # token inválido ou conta divergente: nada é escrito; YouTube segue independente
        return
    for entrada in json.loads(Path(args.calendario).read_text(encoding='utf-8')):
        for ep, item, st in publicar(con, entrada, agora):
            print(ep, item, st)


if __name__ == '__main__':
    main()
