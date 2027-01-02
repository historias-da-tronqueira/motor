"""Publica os Reels do Instagram e do Facebook pela API oficial da Meta, seguindo a agenda dos Shorts.

Substitui a rotina do Windsor, que rodava em sessões do Claude e parou quando a cota acabou (07 a 09/12/2026). Roda
no motor, sem gastar cota do Claude:
- a fila é a dos Shorts do YouTube: o plano que o publicar_shorts monta sozinho a partir do calendário e dos cortes
  (agenda_shorts.json, só os já enviados ao canal, com o dia e a hora que o YouTube vai usar), mais a agenda manual da
  ponte sem Actions (data/agenda_shorts_manual.json). Assim os Reels acompanham cada Short sem ninguém mexer na fila;
- cada corte sai às 12h07 ou 18h07 no Instagram (Reel, com o rótulo de IA do próprio Instagram) e no Facebook (Reel);
- legenda: "<título do corte>. A história completa está no canal Histórias da Tronqueira (link no perfil). <3 hashtags
  do longo>", sem link e sem a palavra YouTube (regras da distribuição de 07/12);
- item de reposição (reposicao = true) traz "redes" com as redes que ainda faltam; sem o campo, sai nas duas;
- só publica o que venceu há menos de 6 h: um corte perdido não sai sozinho mais tarde (evita rajada) e fica de
  reserva para uma vaga nova da agenda;
- nunca publica duas vezes a mesma peça na mesma rede: antes de cada envio, procura o título nas legendas das
  últimas publicações da conta (pega também o que saiu pelo Windsor) e no banco de estado;
- intenção gravada antes da chamada; envio interrompido no meio vira "resultado_incerto" e não é repetido às cegas.

    publicar_reels.py --banco estado/tronqueira.db --agenda agenda_shorts.json data/agenda_shorts_manual.json [--agora ISO]
                      [--conferir]   só lê as contas e lista o que sairia, sem publicar
                      [--registro docs/registros/distribuicao.md]   anota cada post publicado
"""
import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import meta  # noqa: E402

BRT = timezone(timedelta(hours=-3))
ATRASO_REDES = timedelta(minutes=7)        # 12:00 do YouTube -> 12:07 nas redes da Meta
JANELA = timedelta(hours=6)
REDES = ('ig', 'fb')
MAX_TENTATIVAS = 3
INVISIVEIS = RAIZ / 'data' / 'facebook_invisiveis.json'
RECUPERAR_POR_DIA = 2
RECUPERAR_HORAS = range(9, 23)             # de Brasília
RECUPERAR_FOLGA = timedelta(hours=2, minutes=30)     # entre qualquer post do Facebook e uma recuperação
CONVITE = 'A história completa está no canal Histórias da Tronqueira (link no perfil).'


def preparar(con):
    con.execute("""CREATE TABLE IF NOT EXISTS publicacoes_redes (episodio TEXT, item TEXT, quando TEXT,
                   status TEXT, id_externo TEXT, erro TEXT, tentativas INTEGER DEFAULT 0, em TEXT,
                   PRIMARY KEY (episodio, item))""")


def _norm(t: str) -> str:
    t = unicodedata.normalize('NFKD', t or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', ' ', t).strip()


def titulo_corte(item: dict) -> str:
    return (item.get('titulo') or '').replace('#shorts', '').strip()


def legenda(item: dict, hashtags: list) -> str:
    t = titulo_corte(item).rstrip('.!?')
    texto = f'{t}. {CONVITE}'
    if hashtags:
        texto += ' ' + ' '.join(hashtags[:3])
    return texto


def quando(item: dict) -> datetime:
    h, m = (int(x) for x in item['hora'].split(':'))
    d = datetime.strptime(item['dia'], '%Y-%m-%d').replace(hour=h, minute=m, tzinfo=BRT)
    return (d + ATRASO_REDES).astimezone(timezone.utc)


def redes_do_item(item: dict) -> tuple:
    """Redes em que o item sai. Item de reposição traz "redes" (ex.: só "fb", quando o Instagram já tem a peça)."""
    pedidas = item.get('redes')
    return REDES if not pedidas else tuple(r for r in REDES if r in pedidas)


def carregar_agenda(caminhos: list, reservas: list | None = None) -> list:
    """Junta as filas, sem repetir corte (episódio + número). Do plano automático entram só os Shorts já enviados ao
    YouTube, com vaga: é o que vai ao ar no canal. Item de reposição conta à parte do corte original. Arquivo que
    falta ou vem quebrado é ignorado. Quem perde a vaga para outra peça vai para a lista `reservas`, quando ela é dada."""
    vistos, vagas, saida = set(), set(), []
    for c in caminhos:
        try:
            itens = json.loads(Path(c).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            print(f'agenda {c}: ausente ou ilegível, seguindo sem ela')
            continue
        for i in itens if isinstance(itens, list) else []:
            if not isinstance(i, dict) or not i.get('dia') or not i.get('hora') or not i.get('arquivo'):
                continue
            if 'enviado' in i and not i['enviado']:
                continue
            # Reposição volta a postar um corte antigo só nas redes que ficaram sem ele: não é o mesmo item do plano.
            k = (i.get('episodio'), int(i.get('n') or 0), bool(i.get('reposicao')))
            if k in vistos:
                continue
            vaga = (str(i['dia'])[:10], str(i['hora'])[:5])
            if vaga in vagas:
                # Uma peça por vaga (2 por dia, regra do canal): o plano do YouTube vem primeiro e ganha a vaga; a
                # agenda manual só preenche vaga vazia. O corte que perde a vaga fica de reserva para outro dia.
                print(f"vaga {vaga[0]} {vaga[1]} já ocupada: {i.get('episodio')} corte {i.get('n')} fica de reserva")
                if reservas is not None:
                    reservas.append({**i, 'dia': vaga[0], 'hora': vaga[1]})
                continue
            vistos.add(k)
            vagas.add(vaga)
            saida.append({**i, 'dia': vaga[0], 'hora': vaga[1]})
    return sorted(saida, key=lambda i: (i['dia'], i['hora']))


def vencidos(agenda: list, agora: datetime) -> list:
    """Itens da agenda cujo horário nas redes já chegou e não passou da janela."""
    return [i for i in agenda if quando(i) <= agora <= quando(i) + JANELA]


VAGAS = ('12:00', '18:00')
REPOR_DIAS = 30      # do plano do YouTube, só volta o corte do último mês; a agenda manual não tem esse limite


def vaga_atual(agora: datetime):
    """(dia, hora) da vaga em curso, ou None fora das janelas."""
    local = agora.astimezone(BRT)
    for d in (local, local - timedelta(days=1)):
        for h in reversed(VAGAS):
            v = {'dia': d.strftime('%Y-%m-%d'), 'hora': h}
            if quando(v) <= agora <= quando(v) + JANELA:
                return v['dia'], h
    return None


ESPERA_MAX = timedelta(minutes=20)


def falta_para_a_vaga(agora: datetime) -> float:
    """Segundos até a próxima vaga do dia, se ela abre em até 20 min; senão, zero. O GitHub dispara quando quer: em
    26/12 a execução começou às 18h04, três minutos antes da vaga, e terminou sem publicar."""
    local = agora.astimezone(BRT)
    for h in VAGAS:
        q = quando({'dia': local.strftime('%Y-%m-%d'), 'hora': h})
        if timedelta(0) < q - agora <= ESPERA_MAX:
            return (q - agora).total_seconds()
    return 0.0


def escolher_reposicao(con, candidatos: list, agora: datetime, publicados: dict, no_registro: set, feitos: list) -> list:
    """Cortes atrasados para a vaga em curso, um por rede, só onde a vaga ficou livre (22/12/2026).

    O plano do YouTube ocupa quase todas as vagas, muitas com corte que a rede já tem; o que perdia a vaga ou falhava
    não voltava mais. Só entra corte cuja data aprovada já passou, e só se a conta foi lida (lista vazia pode ser falha
    de leitura, e aí não se publica às cegas)."""
    vaga = vaga_atual(agora)
    if not vaga:
        return []
    inicio = quando({'dia': vaga[0], 'hora': vaga[1]})
    escolhidos = {}
    for rede in REDES:
        if not publicados.get(rede):
            continue
        prefixo = f'{rede}_reel_'
        if any(ch.startswith(prefixo) and st != 'já publicado' for _, ch, st in feitos):
            continue          # a vaga já foi usada (ou tentada) nesta execução
        usada = [e for e, x in con.execute("SELECT em, id_externo FROM publicacoes_redes WHERE item LIKE ? AND "
                                           "status IN ('ok', 'resultado_incerto')", (prefixo + '%',))
                 if not str(x or '').startswith('já publicado') and e and datetime.fromisoformat(e) >= inicio]
        if usada:
            continue
        for it in sorted(candidatos, key=lambda i: (i['dia'], i['hora'])):
            q = quando(it)
            if q >= inicio or rede not in redes_do_item(it):
                continue
            if not it.get('reposicao') and (agora - q > timedelta(days=REPOR_DIAS)
                                            or (it['episodio'], int(it['n']), rede) in no_registro):
                continue
            st = _estado(con, it['episodio'], f"{prefixo}{it['n']}")
            if st and (st[0] in ('ok', 'resultado_incerto', 'enviando') or (st[1] or 0) >= MAX_TENTATIVAS):
                continue
            if ja_saiu(publicados, rede, it):
                continue
            k = (it['episodio'], int(it['n']))
            novo = escolhidos.setdefault(k, {**it, 'dia': vaga[0], 'hora': vaga[1], 'redes': []})
            novo['redes'].append(rede)
            break
    return list(escolhidos.values())


def _estado(con, ep, chave):
    return con.execute('SELECT status, tentativas FROM publicacoes_redes WHERE episodio=? AND item=?',
                       (ep, chave)).fetchone()


def _registrar(con, ep, chave, q, status, id_externo=None, erro=None):
    con.execute("""INSERT INTO publicacoes_redes (episodio, item, quando, status, id_externo, erro, tentativas, em)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(episodio, item) DO UPDATE SET status=excluded.status, id_externo=excluded.id_externo,
                   erro=excluded.erro, tentativas=publicacoes_redes.tentativas + excluded.tentativas, em=excluded.em""",
                (ep, chave, q.isoformat(), status, id_externo, erro, 1 if status == 'enviando' else 0,
                 datetime.now(timezone.utc).isoformat()))
    con.commit()


def invisiveis(caminho=None) -> dict:
    """data/facebook_invisiveis.json: o que o aplicativo em modo de desenvolvimento pôs na Página e o público não vê."""
    try:
        return json.loads(Path(caminho or INVISIVEIS).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def ja_publicados(cfg: dict, http) -> dict:
    """{'ig': [legendas normalizadas], 'fb': [...]} das últimas publicações das contas (o que saiu por qualquer via)."""
    tk, ocultos = cfg['META_PAGE_TOKEN'], set(map(str, invisiveis().get('ids', [])))
    ig = meta._json(http.get(f"{meta.GRAPH}/{cfg['META_IG_ID']}/media", timeout=60,
                             params={'fields': 'id,caption,timestamp', 'limit': 100, 'access_token': tk}))
    fb = []
    for borda, campo in (('video_reels', 'description'), ('videos', 'description')):
        try:
            r = meta._json(http.get(f"{meta.GRAPH}/{cfg['META_PAGE_ID']}/{borda}", timeout=60,
                                    params={'fields': f'id,{campo}', 'limit': 100, 'access_token': tk}))
            fb += [_norm(x.get(campo)) for x in r.get('data', []) if str(x.get('id')) not in ocultos]
        except meta.ErroMeta:
            continue
    return {'ig': [_norm(x.get('caption')) for x in ig.get('data', [])], 'fb': fb}


def ja_saiu(publicados: dict, rede: str, item: dict) -> bool:
    alvo = _norm(titulo_corte(item))
    return bool(alvo) and any(alvo in leg for leg in publicados.get(rede, []))


def conferir_contas(cfg: dict, http) -> None:
    """Antes de qualquer escrita: o token lê a página e o Instagram esperados."""
    pg = meta._json(http.get(f"{meta.GRAPH}/{cfg['META_PAGE_ID']}", timeout=60,
                             params={'fields': 'id,name,instagram_business_account',
                                     'access_token': cfg['META_PAGE_TOKEN']}))
    ig = (pg.get('instagram_business_account') or {}).get('id')
    if pg.get('id') != cfg['META_PAGE_ID'] or ig != cfg['META_IG_ID']:
        raise meta.ErroMeta(f"conta divergente: página {pg.get('id')} / Instagram {ig}")


def _gh(*args) -> str:
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True, text=True).stdout


def hashtags_do_longo(ep: str) -> list:
    from tronqueira.config import repo_dados
    rel = json.loads(_gh(f'repos/{repo_dados()}/releases/tags/midia-{ep}'))
    aid = next(a['id'] for a in rel['assets'] if a['name'] == 'metadados.json')
    md = json.loads(_gh('-H', 'Accept: application/octet-stream', f'repos/{repo_dados()}/releases/assets/{aid}'))
    ult = (md.get('descricao') or '').strip().splitlines()
    return [h for h in (ult[-1].split() if ult else []) if h.startswith('#')]


def baixar_corte(item: dict, pasta: Path) -> Path:
    """O corte vem do release midia-<EP> ou, se foi feito na sessão, da branch cortes-extras."""
    import requests
    from agenda_manual import url_assinada
    destino = pasta / f"{item['episodio']}_{item['arquivo']}"
    if not destino.exists():
        r = requests.get(url_assinada(item['episodio'], item['arquivo']), timeout=600)
        r.raise_for_status()
        destino.write_bytes(r.content)
    return destino


def url_do_corte(item: dict, pasta=None) -> str:
    from agenda_manual import url_assinada
    return url_assinada(item['episodio'], item['arquivo'])


REDE_DO_REGISTRO = {'instagram': 'ig', 'facebook': 'fb'}


def publicados_no_registro(registro) -> set:
    """(episódio, corte, rede) já anotados como publicados em docs/registros/distribuicao.md, por qualquer via
    (rotina do Windsor, motor ou à mão). É a guarda contra repetição quando a conta não pode ser lida na hora."""
    feitos = set()
    try:
        linhas = Path(registro).read_text(encoding='utf-8').splitlines()
    except (OSError, TypeError):
        return feitos
    for l in linhas:
        m = re.match(r'\|\s*\d{4}-\d{2}-\d{2}\s*\|[^|]*\|\s*(EP-\d{4})\s*\|\s*corte_(\d+)\s*\|([^|]*)\|', l)
        if not m:
            continue
        for nome, rede in REDE_DO_REGISTRO.items():
            if nome in m.group(3).lower():
                feitos.add((m.group(1), int(m.group(2)), rede))
    return feitos


def _story_pendente(con, ep: str, n) -> tuple:
    """(falta o story?, estado do story). Só repete nos stories o Reel que este publicador pôs no ar: o Reel
    encontrado na conta (saiu por outra via) fica fora, e o story também respeita o limite de tentativas."""
    reel = con.execute('SELECT status, id_externo FROM publicacoes_redes WHERE episodio=? AND item=?',
                       (ep, f'ig_reel_{n}')).fetchone()
    st = _estado(con, ep, f'ig_story_{n}')
    if not reel or reel[0] != 'ok' or str(reel[1] or '').startswith('já publicado'):
        return False, st
    if st and (st[0] in ('ok', 'resultado_incerto') or (st[1] or 0) >= MAX_TENTATIVAS):
        return False, st
    return True, st


def para_story(arq, limite: float = 60.0) -> tuple:
    """(arquivo, cortado?). Story aceita no máximo 60 s e os cortes têm até 80: o que passa fica em 59 s com 1 s de fade.
    Sem isto a Meta recusava todos com 2207032 (22 a 24/12/2026)."""
    arq = Path(arq)
    try:
        dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0',
                                    str(arq)], check=True, capture_output=True, text=True).stdout.strip())
    except (OSError, ValueError, subprocess.CalledProcessError):
        return arq, False
    if dur < limite:
        return arq, False
    saida = arq.with_name(f'story_{arq.name}')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(arq), '-t', '59', '-vf', 'fade=t=out:st=58:d=1',
                    '-af', 'afade=t=out:st=58:d=1', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt',
                    'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(saida)], check=True)
    return saida, True


def url_do_story(it: dict, arq, rodar=subprocess.run, assinar=None) -> str:
    """Guarda o corte de 59 s no release do episódio e devolve o link assinado. O envio direto dos bytes falha sempre na
    Meta (ProcessingFailedError, visto de 21 a 25/12/2026): sem link próprio, o story cortado nunca sairia."""
    from agenda_manual import repo_dados, url_assinada
    nome = f"stories__corte_{it['n']}.mp4"
    destino = Path(arq).with_name(nome)
    if destino != Path(arq):
        destino.write_bytes(Path(arq).read_bytes())
    try:
        rodar(['gh', 'release', 'upload', f"midia-{it['episodio']}", str(destino), '-R', repo_dados(), '--clobber'],
              check=True, capture_output=True, text=True)
        return (assinar or url_assinada)(it['episodio'], nome, exato=True)
    except (SystemExit, subprocess.CalledProcessError) as e:     # SystemExit derrubaria o publicador inteiro
        raise RuntimeError(f"link do story: {str(getattr(e, 'stderr', '') or e)[:200]}") from e


def _story(con, it: dict, st, cfg: dict, http, envio, baixar, pasta: Path, conferir: bool) -> tuple:
    """Repete o Reel do item nos stories. Nunca levanta: erro no story não desfaz nem segura o Reel."""
    ep, q, chave = it['episodio'], quando(it), f"ig_story_{it['n']}"
    if st and st[0] == 'enviando':
        if not conferir:
            _registrar(con, ep, chave, q, 'resultado_incerto', erro='envio anterior interrompido')
        return ep, chave, 'resultado_incerto'
    if conferir:
        return ep, chave, 'sairia agora'
    _registrar(con, ep, chave, q, 'enviando')
    try:
        arq, cortado = para_story(baixar(it, pasta))
        extra = ({'link': (lambda: url_do_story(it, arq)) if cortado else (lambda: url_do_corte(it))}
                 if getattr(envio, 'ACEITA_LINK', False) else {})
        ident = envio.story_instagram(arq, cfg, http, **extra)
        _registrar(con, ep, chave, q, 'ok', id_externo=str(ident))
        return ep, chave, f'ok {ident}'
    except Exception as e:   # noqa: BLE001
        _registrar(con, ep, chave, q, 'erro', erro=f'{type(e).__name__}: {e}'[:1000])
        return ep, chave, f'story com erro (o Reel segue publicado): {e}'


def publicar(con, agenda: list, agora: datetime, cfg: dict, http=None, envio=meta, conferir=False,
             hashtags=hashtags_do_longo, baixar=baixar_corte, registro=None, ler_conta=True, reserva=None,
             stories=True, candidatos=None, por_rede=None) -> list:
    """[(episodio, item, status)] do que foi feito (ou seria feito, com conferir=True).

    reserva: segunda via (Windsor) usada só quando a primeira falha num post. Antes de usá-la, a conta é lida de novo,
    para não repetir um post que a primeira via chegou a publicar apesar do erro.
    stories: cada Reel que este publicador põe no Instagram é repetido nos stories logo depois (pedido do titular
    em 15/12). Só vale para o envio direto pela Meta, que sabe fazer story.
    por_rede: via própria de uma rede ({'fb': Windsor}). Nela não há reserva: a outra via publicaria sem ninguém ver.
    candidatos: cortes atrasados que podem ocupar a vaga que ficar livre (ver escolher_reposicao)."""
    http = meta._http(http)
    stories = stories and hasattr(envio, 'story_instagram') and not getattr(envio, 'usa_url', False)
    no_registro = publicados_no_registro(registro) if registro else set()
    pendentes, stories_pendentes = [], []
    for it in vencidos(agenda, agora):
        for rede in redes_do_item(it):
            chave = f"{rede}_reel_{it['n']}"
            st = _estado(con, it['episodio'], chave)
            if st and (st[0] in ('ok', 'resultado_incerto') or (st[1] or 0) >= MAX_TENTATIVAS):
                if stories and rede == 'ig':
                    falta, st_story = _story_pendente(con, it['episodio'], it['n'])
                    if falta:
                        stories_pendentes.append((it, st_story))
                continue
            pendentes.append((it, rede, chave, st))
    repor = bool(candidatos) and ler_conta and vaga_atual(agora) is not None
    if not pendentes and not stories_pendentes and not repor:
        return []
    publicados = ja_publicados(cfg, http) if ler_conta and (pendentes or repor) else {}
    feitos, pasta, tags = [], Path(tempfile.mkdtemp()), {}
    for it, rede, chave, st in pendentes:
        ep, q = it['episodio'], quando(it)
        if (ep, int(it['n']), rede) in no_registro and not it.get('reposicao') or ja_saiu(publicados, rede, it):
            if not conferir:
                _registrar(con, ep, chave, q, 'ok', id_externo='já publicado (encontrado na conta)')
            feitos.append((ep, chave, 'já publicado'))
            continue
        if st and st[0] == 'enviando':
            # a execução anterior caiu no meio do envio e o post não aparece na conta: não reenvia às cegas
            if not conferir:
                _registrar(con, ep, chave, q, 'resultado_incerto', erro='envio anterior interrompido')
            feitos.append((ep, chave, 'resultado_incerto'))
            continue
        if conferir:
            feitos.append((ep, chave, 'sairia agora'))
            if stories and rede == 'ig':
                stories_pendentes.append((it, None))
            continue
        _registrar(con, ep, chave, q, 'enviando')          # intenção gravada antes da chamada externa
        texto = None
        try:
            if ep not in tags:
                tags[ep] = hashtags(ep)
            texto = legenda(it, tags[ep])
            ident = _enviar((por_rede or {}).get(rede, envio), rede, it, texto, cfg, http, baixar, pasta)
            _registrar(con, ep, chave, q, 'ok', id_externo=str(ident))
            publicados.setdefault(rede, []).append(_norm(texto))
            feitos.append((ep, chave, f'ok {ident}'))
            if stories and rede == 'ig':
                stories_pendentes.append((it, _estado(con, ep, f"ig_story_{it['n']}")))
        except Exception as e:   # noqa: BLE001  uma rede com erro não segura a outra
            erro = f'{type(e).__name__}: {e}'
            if reserva is not None and texto is not None and rede not in (por_rede or {}):
                try:
                    if ler_conta and ja_saiu(ja_publicados(cfg, http), rede, it):
                        _registrar(con, ep, chave, q, 'ok', id_externo='publicado apesar do erro (conferido na conta)')
                        feitos.append((ep, chave, 'ok (conferido na conta)'))
                        continue
                    ident = _enviar(reserva, rede, it, texto, cfg, http, baixar, pasta)
                    _registrar(con, ep, chave, q, 'ok', id_externo=f'{ident} (reserva)')
                    publicados.setdefault(rede, []).append(_norm(texto))
                    feitos.append((ep, chave, f'ok {ident} (reserva)'))
                    if stories and rede == 'ig':
                        stories_pendentes.append((it, _estado(con, ep, f"ig_story_{it['n']}")))
                    continue
                except Exception as e2:   # noqa: BLE001
                    erro += f' | reserva: {type(e2).__name__}: {e2}'
            _registrar(con, ep, chave, q, 'erro', erro=erro[:1000])
            feitos.append((ep, chave, f'erro: {erro}'))
    # os stories vêm depois de todos os Reels, para um story lento ou com erro nunca atrasar um Reel
    for it, st in stories_pendentes:
        feitos.append(_story(con, it, st, cfg, http, envio, baixar, pasta, conferir))
    if repor:
        extra = escolher_reposicao(con, candidatos, agora, publicados, no_registro, feitos)
        if extra:
            print('vaga livre, entra reposição: ' + '; '.join(
                f"{i['episodio']} corte {i['n']} ({', '.join(i['redes'])})" for i in extra))
            feitos += publicar(con, extra, agora, cfg, http, envio=envio, conferir=conferir, hashtags=hashtags,
                               baixar=baixar, registro=registro, ler_conta=ler_conta, reserva=reserva, stories=stories,
                               por_rede=por_rede)
    return feitos


def recuperar_facebook(con, lista: list, agora: datetime, via, publicados: list, hashtags=hashtags_do_longo,
                       conferir=False) -> list:
    """Põe de novo na Página, por uma via que o público vê, um corte que só existia invisível. Até 2 por dia, das 9h às
    23h de Brasília, com folga do último post do Facebook. `publicados` já vem sem os invisíveis."""
    if agora.astimezone(BRT).hour not in RECUPERAR_HORAS or not publicados:
        return []
    hoje = agora.astimezone(BRT).date()
    ok = [(i, datetime.fromisoformat(e)) for i, e in con.execute(
        "SELECT item, em FROM publicacoes_redes WHERE item LIKE 'fb_%' AND status IN ('ok', 'enviando', "
        "'resultado_incerto') AND COALESCE(id_externo, '') NOT LIKE 'já publicado%'") if e]
    if any(agora - e < RECUPERAR_FOLGA for _, e in ok):
        return []
    if sum(1 for i, e in ok if i.startswith('fb_recup_') and e.astimezone(BRT).date() == hoje) >= RECUPERAR_POR_DIA:
        return []
    for it in lista:
        ep, chave = it['episodio'], f"fb_recup_{it['n']}"
        st = _estado(con, ep, chave)
        if it.get('republicado') or ja_saiu({'fb': publicados}, 'fb', it) \
                or st and (st[0] != 'erro' or (st[1] or 0) >= MAX_TENTATIVAS):
            continue
        if conferir:
            return [(ep, chave, 'sairia agora')]
        _registrar(con, ep, chave, agora, 'enviando')
        try:
            ident = via.reel_facebook(url_do_corte(it), legenda(it, hashtags(ep)))
        except Exception as e:   # noqa: BLE001
            _registrar(con, ep, chave, agora, 'erro', erro=f'{type(e).__name__}: {e}'[:1000])
            return [(ep, chave, f'erro: {type(e).__name__}: {e}')]
        _registrar(con, ep, chave, agora, 'ok', id_externo=str(ident))
        return [(ep, chave, f'ok {ident}')]
    return []


def _enviar(via, rede, it, texto, cfg, http, baixar, pasta):
    arq = url_do_corte(it) if getattr(via, 'usa_url', False) else baixar(it, pasta)
    fn = via.reel_instagram if rede == 'ig' else via.reel_facebook
    extra = {'link': lambda: url_do_corte(it)} if rede == 'ig' and getattr(via, 'ACEITA_LINK', False) else {}
    return fn(arq, texto, cfg, http, **extra)


def anotar(registro: Path, agora: datetime, feitos: list, via: str = 'Meta direto', via_facebook: str = '') -> None:
    linhas = []
    for ep, chave, st in feitos:
        if not st.startswith('ok '):
            continue
        rede, tipo, n = chave.split('_')
        nome = 'instagram' if rede == 'ig' else 'facebook'
        if tipo == 'story':
            nome = 'instagram stories'
        linhas.append(f"| {agora.astimezone(BRT):%Y-%m-%d} | {agora.astimezone(BRT):%H:%M} | {ep} | corte_{n} | "
                      f"{nome} ({via_facebook or via if rede == 'fb' else via}, {st[3:]}) | publicador próprio do motor |")
    if linhas:
        with open(registro, 'a', encoding='utf-8') as f:
            f.write('\n'.join(linhas) + '\n')


def sem_rede(itens: list, rede: str) -> list:
    saida = [{**i, 'redes': [r for r in redes_do_item(i) if r != rede]} for i in itens]
    return [i for i in saida if i['redes']]


def sem_agendados(itens: list, caminho=None) -> list:
    """Tira o Facebook dos cortes que já estão agendados na Página por fora do motor: o post agendado só aparece na
    leitura da conta depois de sair, e o motor publicaria o mesmo corte minutos antes ou depois."""
    try:
        dados = json.loads(Path(caminho or RAIZ / 'data' / 'facebook_agenda.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return itens
    fora = {(a['episodio'], int(a['n'])) for a in dados.get('agendados', [])}
    return [x for i in itens for x in (sem_rede([i], 'fb') if (i['episodio'], int(i['n'])) in fora else [i])]


def via_do_facebook() -> str:
    try:
        return json.loads((RAIZ / 'data' / 'publicador_reels.json').read_text(encoding='utf-8')).get('facebook_via', '')
    except (OSError, ValueError):
        return ''


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--agenda', required=True, nargs='+')
    a.add_argument('--agora')
    a.add_argument('--conferir', action='store_true')
    a.add_argument('--registro')
    a.add_argument('--sem-stories', action='store_true', help='publica só os Reels, sem repetir nos stories')
    args = a.parse_args()
    if not args.conferir:
        from tronqueira import pausa
        pausa.parar_se_pausado('publicar_reels')
    nomes = ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID', 'META_APP_ID')
    cfg = {k: os.environ.get(k, '') for k in nomes}
    agora = datetime.fromisoformat(args.agora) if args.agora else datetime.now(timezone.utc)
    http = meta._http(None)
    envio, ler_conta = None, True
    if all(cfg.values()):
        try:
            conferir_contas(cfg, http)
            envio = meta
            print('Meta direto: página e Instagram batem com os secrets')
        except Exception as e:   # noqa: BLE001
            print(f'Meta direto suspensa: {e}')
    if envio is None and os.environ.get('WINDSOR_API_KEY'):
        from tronqueira import windsor
        try:
            acoes = windsor.acoes_disponiveis('instagram') + windsor.acoes_disponiveis('facebook_organic')
            faltam = {'create_video_post', 'create_reel'} - set(acoes)
            if faltam:
                raise windsor.ErroWindsor(f'ações ausentes: {sorted(faltam)}')
            envio, ler_conta = windsor.Envio(), False
            print('Windsor: chave conferida, ações de Reel disponíveis (guarda: banco + registro de distribuição)')
        except Exception as e:   # noqa: BLE001
            print(f'Windsor suspenso: {e}')
    if envio is None:
        print('nenhuma via de publicação disponível (token da Meta inválido e sem chave do Windsor): nada escrito')
        return 1
    con = sqlite3.connect(args.banco)
    preparar(con)
    sem_vaga = []
    agenda = carregar_agenda(args.agenda, sem_vaga)
    if via_do_facebook() == 'agendado':
        agenda, sem_vaga = sem_rede(agenda, 'fb'), sem_rede(sem_vaga, 'fb')
        print('Facebook fora do motor: sai do que está agendado pelo Windsor (data/facebook_agenda.json)')
    else:
        agenda, sem_vaga = sem_agendados(agenda), sem_agendados(sem_vaga)
    print(f'{len(agenda)} cortes na fila (plano do YouTube + agenda manual)')
    reserva = None
    if envio is meta and os.environ.get('WINDSOR_API_KEY'):
        from tronqueira import windsor
        reserva = windsor.Envio()          # só entra se a Meta recusar um post
    por_rede = {'fb': reserva} if reserva and via_do_facebook() == 'windsor' else None
    if por_rede:
        print('Facebook pelo Windsor (o aplicativo próprio publica sem o público ver)')

    def passada(quando_agora):
        return publicar(con, agenda, quando_agora, cfg, http, envio=envio, conferir=args.conferir, registro=args.registro,
                        ler_conta=ler_conta, reserva=reserva, stories=not args.sem_stories, candidatos=agenda + sem_vaga,
                        por_rede=por_rede)
    feitos = passada(agora)
    # primeiro o que já venceu; só espera quando não havia nada, para não deixar vencer a vaga anterior
    if not feitos and not args.conferir and not args.agora and (falta := falta_para_a_vaga(datetime.now(timezone.utc))):
        print(f'nada vencido; a vaga abre em {falta / 60:.0f} min: espera e publica', flush=True)
        time.sleep(falta + 5)
        agora = datetime.now(timezone.utc)
        feitos = passada(agora)
    if por_rede and not any(ch.startswith('fb_') for _, ch, _ in feitos):
        feitos += recuperar_facebook(con, invisiveis().get('cortes', []), agora, reserva, ja_publicados(cfg, http)['fb'],
                                     conferir=args.conferir)
    for f in feitos:
        print(*f)
    if not feitos:
        print('nada vencido agora')
    if args.registro and not args.conferir:
        anotar(Path(args.registro), agora, feitos, 'Windsor API' if getattr(envio, 'usa_url', False) else 'Meta direto',
               'Windsor API' if por_rede else '')
    return 1 if any(st.startswith('erro') for _, _, st in feitos) else 0


if __name__ == '__main__':
    sys.exit(main())
