"""Publicador único dos Shorts (decisão de 27/11/2026): agenda 1 corte por dia às 12h (2 por dia, 12h e 18h, a partir de 1/12), depois do longo-pai.

    publicar_shorts.py            # envia o que estreia nos próximos 8 dias (até 6 por execução)
    publicar_shorts.py --simular  # só monta e grava o plano (agenda_shorts.json), sem enviar
    publicar_shorts.py --etiquetar [--simular]  # migração: põe a tag da chave nos Shorts antigos reconhecidos pelo
                                                # título único (sem reenviar nada); com --simular só lista

Lê docs/calendario_lancamento.json (longos com youtube_video_id) e os releases midia-<EP>.
É idempotente pelo título: o que já está no canal não é reenviado."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import pausa, shorts, youtube  # noqa: E402


def baixar(ep, nome, pasta):
    # -R: no motor público o diretório de trabalho é o repositório do código; as mídias moram no dos dados.
    from tronqueira.config import repo_dados
    subprocess.run(['gh', 'release', 'download', f'midia-{ep}', '-R', repo_dados(), '-p', nome, '-D', str(pasta),
                    '--clobber'], check=True)
    return Path(pasta) / nome


RAMO_EXTRAS = 'cortes-extras'


def do_ramo(ep, nome):
    """Conteúdo bruto de <ep>/<nome> na branch cortes-extras do repositório dos dados, ou None se não houver."""
    from tronqueira.config import repo_dados
    r = subprocess.run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw',
                        f'repos/{repo_dados()}/contents/{ep}/{nome}?ref={RAMO_EXTRAS}'], capture_output=True)
    return r.stdout if r.returncode == 0 and r.stdout else None


def cortes_do_episodio(ep, pasta) -> list:
    """cortes.json do release, completado pelos cortes feitos na sessão (branch cortes-extras)."""
    try:
        do_release = json.loads(baixar(ep, 'cortes__cortes.json', pasta).read_text(encoding='utf-8'))
    except subprocess.CalledProcessError:
        do_release = []
    bruto = do_ramo(ep, 'cortes.json')
    try:
        ramo = json.loads(bruto) if bruto else None
    except ValueError:
        ramo = None
    return shorts.mesclar_cortes(do_release, ramo if isinstance(ramo, list) else None)


def baixar_corte(ep, arquivo, pasta) -> Path:
    """O vídeo do corte vem do release midia-<EP> ou, se foi feito na sessão, da branch cortes-extras."""
    try:
        return baixar(ep, f'cortes__{arquivo}', pasta)
    except subprocess.CalledProcessError:
        bruto = do_ramo(ep, arquivo)
        if not bruto:
            raise
        destino = Path(pasta) / f'{ep}_{arquivo}'
        destino.write_bytes(bruto)
        return destino


def envios_do_canal(tk):
    canal = youtube.get(f'{youtube.API}/channels', {'part': 'contentDetails', 'mine': 'true'}, tk)['items'][0]
    up = canal['contentDetails']['relatedPlaylists']['uploads']
    ids, pg = [], None
    while True:
        p = {'part': 'contentDetails', 'playlistId': up, 'maxResults': 50, **({'pageToken': pg} if pg else {})}
        r = youtube.get(f'{youtube.API}/playlistItems', p, tk)
        ids += [i['contentDetails']['videoId'] for i in r.get('items', [])]
        pg = r.get('nextPageToken')
        if not pg:
            break
    vids = []
    for k in range(0, len(ids), 50):
        r = youtube.get(f'{youtube.API}/videos', {'part': 'snippet,status', 'id': ','.join(ids[k:k + 50])}, tk)
        vids += r.get('items', [])
    return vids


def ids_conhecidos(banco) -> set:
    """IDs de vídeos do canal já registrados no estado (videos_canal e shorts_chaves). Vazio se não houver banco."""
    import sqlite3
    if not banco or not Path(banco).exists():
        return set()
    try:
        con = sqlite3.connect(banco)
        return {r[0] for r in con.execute('SELECT video_id FROM videos_canal UNION SELECT video_id FROM shorts_chaves')}
    except sqlite3.Error:
        return set()


def completar_envios(tk, vids, conhecidos, get=None) -> list:
    """A lista de envios do canal (playlistItems) às vezes omite vídeo: em 20/12/2026 o Short público K5cisdZTkR8
    (EP-0007 corte 1) sumiu dela, e o plano quis enviá-lo de novo. O que o estado conhece e a lista não trouxe é lido
    direto pelo id; vídeo apagado simplesmente não volta."""
    get = get or youtube.get
    faltam = sorted(set(conhecidos) - {v['id'] for v in vids})
    extras = []
    for k in range(0, len(faltam), 50):
        r = get(f'{youtube.API}/videos', {'part': 'snippet,status', 'id': ','.join(faltam[k:k + 50])}, tk)
        extras += r.get('items', [])
    if extras:
        print(f"AVISO: a lista de envios omitiu {len(extras)} vídeo(s) do canal, lidos pelo id: "
              + ', '.join(v['id'] for v in extras))
    return vids + extras


def dia_do_video(v) -> datetime:
    """Instante em que o Short estreia (agendado) ou estreou."""
    quando = v['status'].get('publishAt') or v['snippet']['publishedAt']
    return datetime.fromisoformat(quando.replace('Z', '+00:00'))


def separar_envios(vids):
    """Shorts no canal: (antigos sem chave: título -> instante, com chave: chave -> instante, recusados).
    Chave repetida (o mesmo corte enviado duas vezes): vale o envio mais antigo, e cada cópia entra em ocupados com
    um nome próprio, para a vaga dela continuar ocupada. Antes (19/12/2026) a última cópia lida apagava as outras, e o
    plano punha um corte novo no mesmo horário de uma cópia já agendada."""
    ocupados, por_chave, recusados = {}, {}, set()
    copias = 0
    for v in vids:
        tit = v['snippet']['title']
        chave = shorts.chave_de_tags(v['snippet'].get('tags'))
        if not chave and not tit.endswith('#shorts'):
            continue
        if v['status'].get('uploadStatus') in ('rejected', 'failed', 'deleted'):
            recusados.add(chave or tit)
            continue
        if chave:
            quando = dia_do_video(v)
            if chave in por_chave:
                copias += 1
                cedo, tarde = sorted((por_chave[chave], quando))
                por_chave[chave] = cedo
                ocupados[f'{chave} (cópia {copias})'] = tarde
                print(f'AVISO: {chave} está no canal mais de uma vez; a cópia de {tarde.isoformat()} ocupa a vaga')
            else:
                por_chave[chave] = quando
        else:
            ocupados[tit] = dia_do_video(v)
    return ocupados, por_chave, recusados


CAMPOS_SNIPPET = ('title', 'description', 'tags', 'categoryId', 'defaultLanguage', 'defaultAudioLanguage')


def snippet_com_chave(snippet: dict, chave: str) -> dict:
    """O videos.update substitui o snippet inteiro: copia todos os campos graváveis e só acrescenta a tag."""
    novo = {k: snippet[k] for k in CAMPOS_SNIPPET if snippet.get(k) is not None}
    tags = [t for t in (snippet.get('tags') or []) if not shorts.CHAVE.match(t)]
    novo['tags'] = tags + [chave]
    if sum(len(t) + 1 for t in novo['tags']) > 480:
        raise ValueError(f'tags passariam de 500 caracteres com {chave}')
    return novo


def etiquetar(tk, vids, plano, simular: bool, http=None) -> list:
    """Shorts antigos (sem tag) que o plano reconheceu pelo título único recebem a tag da chave."""
    import requests
    http = http or requests
    sem_chave = {v['snippet']['title']: v for v in vids
                 if v['snippet']['title'].endswith('#shorts') and not shorts.chave_de_tags(v['snippet'].get('tags'))}
    feitos = []
    for p in plano:
        v = sem_chave.get(p['titulo'])
        if not p['enviado'] or v is None:
            continue
        novo = snippet_com_chave(v['snippet'], p['chave'])
        feitos.append({'video_id': v['id'], 'chave': p['chave'], 'titulo': p['titulo']})
        print(('SIMULADO ' if simular else 'ETIQUETADO ') + f"{v['id']} {p['chave']} {p['titulo']}", flush=True)
        if simular:
            continue
        r = http.put(f'{youtube.API}/videos', params={'part': 'snippet'}, timeout=60,
                     headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json'},
                     data=json.dumps({'id': v['id'], 'snippet': novo}))
        r.raise_for_status()
        volta = r.json().get('snippet') or {}
        if shorts.chave_de_tags(volta.get('tags')) != p['chave'] or volta.get('description') != novo.get('description'):
            raise RuntimeError(f"{v['id']}: o YouTube não devolveu o snippet esperado; parar e conferir no Studio")
    return feitos


TITULO_ALERTA = 'Estoque de Shorts abaixo de 5 dias'
TITULOS_ANTIGOS = ('Estoque de Shorts abaixo de 3 dias',)


def alertar_estoque(est, gh=None):
    """Abre a issue de alerta quando o estoque total cai abaixo de 5 dias (folga de 2 dias antes do mínimo de 3) e a
    fecha quando volta. Uma só aberta por vez (o publicador real roda uma vez por dia; as simulações não alertam).
    A issue diz por onde repor: os episódios no ar que ainda aceitam cortes extras."""
    gh = gh or (lambda *a, **k: subprocess.run(['gh', 'api', *a], capture_output=True, text=True, check=True, **k).stdout)
    from tronqueira.config import repo_dados
    repo = repo_dados()
    abertas = [i for i in json.loads(gh(f'repos/{repo}/issues?state=open&per_page=50') or '[]')
               if i.get('title') in (TITULO_ALERTA, *TITULOS_ANTIGOS) and 'pull_request' not in i]
    texto = (f"Estoque de Shorts: {est['dias_total']} dias ({est['enviados']} agendados no YouTube e {est['prontos']} cortes "
             f"prontos, a {est['por_dia']} por dia). Rendimento: {est['rendimento']} cortes aprovados por longo. "
             'O portão de qualidade não baixa: repõe-se com cortes extras dos longos já no ar '
             '(scripts/cortes_extras_sessao.py, sem API paga) e produzindo longos.')
    if est.get('repor_em'):
        texto += ' Episódios que ainda aceitam cortes extras, dos com menos cortes primeiro: ' + ', '.join(est['repor_em']) + '.'
    if est['abaixo_do_minimo']:
        texto = 'ABAIXO DO MÍNIMO DE 3 DIAS. ' + texto
    alerta = est.get('abaixo_do_aviso', est['abaixo_do_minimo'])
    if alerta and not abertas:
        gh(f'repos/{repo}/issues', '-f', f'title={TITULO_ALERTA}', '-f', f'body={texto}')
        return 'aberta'
    if not alerta and abertas:
        for i in abertas:
            gh(f"repos/{repo}/issues/{i['number']}/comments", '-f', f'body=Estoque recuperado. {texto}')
            gh('-X', 'PATCH', f"repos/{repo}/issues/{i['number']}", '-f', 'state=closed')
        return 'fechada'
    return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--simular', action='store_true')
    a.add_argument('--etiquetar', action='store_true')
    a.add_argument('--banco', help='estado (só leitura): IDs conhecidos completam a lista de envios do canal')
    args = a.parse_args()
    if not args.simular:
        pausa.parar_se_pausado('publicar_shorts')
    agora = datetime.now(timezone.utc)
    tk = youtube.token_do_canal()
    vids = completar_envios(tk, envios_do_canal(tk), ids_conhecidos(args.banco))
    ocupados, por_chave, recusados = separar_envios(vids)
    cal = json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
    longos, meta_por_ep = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for e in cal:
            ep = e['episodio']
            meta = json.loads(baixar(ep, 'metadados.json', tmp).read_text(encoding='utf-8'))
            cortes = cortes_do_episodio(ep, tmp)
            meta_por_ep[ep] = meta
            longos.append({'episodio': ep, 'data': date.fromisoformat(e['data']), 'video_id': e.get('youtube_video_id'),
                           'titulo': meta['titulo'],
                           # n = posição em cortes.json contando os que falharam: a mesma numeração do aprendizado
                           'cortes': [{'n': n, 'arquivo': c['arquivo'], 'titulo': c.get('titulo'), 'curto': c.get('curto') is True}
                                      for n, c in enumerate(cortes, 1) if c.get('ok', True)]})
        plano = shorts.planejar(longos, ocupados, agora, por_chave, recusados)
        Path('agenda_shorts.json').write_text(json.dumps(plano, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        if args.etiquetar:
            feitos = etiquetar(tk, vids, plano, args.simular)
            Path('etiquetados.json').write_text(json.dumps(feitos, ensure_ascii=False, indent=1), encoding='utf-8')
            print(f'{len(feitos)} Shorts antigos ' + ('a etiquetar (simulação)' if args.simular else 'etiquetados'))
            return
        est = shorts.estoque(plano, longos, agora)
        Path('estoque_shorts.json').write_text(json.dumps(est, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f"ESTOQUE: {est['dias_enviados']} dias já agendados no YouTube, {est['dias_total']} dias contando os "
              f"{est['prontos']} cortes prontos; rendimento {est['rendimento']} cortes por longo "
              f"({est['longos_com_cortes']} longos)" + (' — ABAIXO DE 3 DIAS' if est['abaixo_do_minimo'] else
                                                         ' — abaixo de 5 dias' if est['abaixo_do_aviso'] else ''))
        if not args.simular:
            alertar_estoque(est)
        fila = shorts.a_enviar(plano, agora)
        quarentena = [p for p in plano if p.get('quarentena')]
        print(f'{len(plano)} cortes no plano; {sum(p["enviado"] for p in plano)} já no canal; {len(fila)} a enviar agora; '
              f'{len(quarentena)} em quarentena')
        for p in plano:
            marca = '(no canal)' if p['enviado'] else f"(QUARENTENA: {p['quarentena']})" if p.get('quarentena') else ''
            print(f"  {p['dia']} {p['hora']} {p['episodio']} corte {p['n']} {marca} {p['titulo']}")
        if args.simular:
            return
        resultados = []
        for p in fila:
            meta = meta_por_ep[p['episodio']]
            corpo = {'snippet': {'title': p['titulo'], 'description': p['descricao'],
                                 'tags': (meta.get('tags') or [])[:10] + ['shorts', p['chave']], 'categoryId': '22',
                                 'defaultLanguage': 'pt-BR', 'defaultAudioLanguage': 'pt-BR'},
                     'status': {'privacyStatus': 'private', 'publishAt': p['instante'].isoformat().replace('+00:00', 'Z'),
                                'selfDeclaredMadeForKids': False, 'containsSyntheticMedia': True,
                                'embeddable': True, 'license': 'youtube'}}
            arq = baixar_corte(p['episodio'], p['arquivo'], tmp)
            try:
                vid = youtube.enviar_video(tk, arq, corpo)
            except Exception as e:  # noqa: BLE001 — um corte com falha não segura os outros
                msg = getattr(getattr(e, 'response', None), 'text', str(e))[:300]
                print('FALHA', p['episodio'], p['n'], msg)
                resultados.append({**p, 'resultado': 'falha', 'erro': msg})
                if 'uploadLimitExceeded' in msg or 'quotaExceeded' in msg or 'rateLimit' in msg:
                    break     # limite: não insistir nesta execução
                continue
            st = youtube.get(f'{youtube.API}/videos', {'part': 'status', 'id': vid}, tk)['items'][0]['status']
            print('ENVIADO', p['episodio'], p['n'], vid, st.get('privacyStatus'), st.get('publishAt'))
            resultados.append({**p, 'resultado': 'agendado', 'video_id': vid, 'status': st})
        Path('resultado_shorts.json').write_text(json.dumps(resultados, ensure_ascii=False, indent=1, default=str),
                                                  encoding='utf-8')
        if any(r['resultado'] == 'falha' for r in resultados):
            sys.exit(1)


if __name__ == '__main__':
    main()
