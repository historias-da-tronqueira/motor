"""Sobe e agenda um episódio longo pelo próprio canal, sem depender do computador do titular.

    publicar_longo.py <EP-XXXX> <publishAt ISO UTC, ex.: 2026-12-04T22:00:00Z>
    publicar_longo.py <EP-XXXX> <hora ISO UTC> --so-facebook   (só agenda na Página um longo que já está no canal)

1. Confere se já existe no canal um vídeo com o mesmo título (não sobe duas vezes).
2. Sobe video_1080p.mp4 do release midia-<EP> como privado com publishAt, conteúdo sintético declarado e
   não destinado a crianças.
3. Roda completar_envio.py (miniatura, legenda, marcação sintética, playlist).
4. Atualiza docs/calendario_lancamento.json (o workflow faz o commit).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import metricas, pausa, youtube  # noqa: E402
from completar_envio import baixar  # noqa: E402


def ja_no_canal(tk, titulo: str):
    canal = youtube.get(f'{youtube.API}/channels', {'part': 'contentDetails', 'mine': 'true'}, tk)['items'][0]
    envios = canal['contentDetails']['relatedPlaylists']['uploads']
    r = youtube.get(f'{youtube.API}/playlistItems', {'part': 'snippet', 'playlistId': envios, 'maxResults': 50}, tk)
    for i in r.get('items', []):
        if i['snippet']['title'].strip() == titulo.strip():
            return i['snippet']['resourceId']['videoId']
    return None


def so_facebook(ep: str, quando: str, cal_path: Path, baixar_meta=None, agendar=None) -> str | None:
    """Agenda na Página um longo que já está no YouTube, sem tocar no YouTube nem na data do calendário.

    20/12/2026: de 14 a 20/12 o Facebook dos longos falhou (KeyError META_IG_ID). O titular pediu tudo em dia; esta
    via repõe esses longos na Página, cada um na hora pedida. Não sobe nada no YouTube: o `main` procuraria o título
    só nos 50 envios mais recentes e, sem achar, subiria o longo de novo."""
    cal = json.loads(cal_path.read_text(encoding='utf-8'))
    item = next((c for c in cal if c['episodio'] == ep), None)
    if item is None or not item.get('youtube_video_id'):
        print(f'Facebook: {ep} não está no calendário com vídeo no YouTube; nada feito')
        return None
    if item.get('facebook_video_id'):
        print(f'Facebook: {ep} já está na Página ({item["facebook_video_id"]}); nada feito')
        return item['facebook_video_id']
    if baixar_meta is None:
        def baixar_meta(e):
            with tempfile.TemporaryDirectory() as tmp:
                return json.loads(baixar(e, 'metadados.json', tmp).read_text(encoding='utf-8'))
    fb = (agendar or facebook_agendado)(ep, baixar_meta(ep), quando)
    if fb:
        dia = (metricas.datetime.fromisoformat(quando.replace('Z', '+00:00')) - metricas.timedelta(hours=3)).date()
        item.update({'facebook_video_id': fb, 'facebook_data': dia.isoformat()})
        cal_path.write_text(json.dumps(cal, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
        print(json.dumps(item, ensure_ascii=False))
    return fb


def main():
    pausa.parar_se_pausado('publicar_longo')
    ep, quando = sys.argv[1], sys.argv[2]
    if '--so-facebook' in sys.argv[3:]:
        sys.exit(0 if so_facebook(ep, quando, RAIZ / 'docs' / 'calendario_lancamento.json') else 1)
    tk = youtube.token_do_canal()
    with tempfile.TemporaryDirectory() as tmp:
        meta = json.loads(baixar(ep, 'metadados.json', tmp).read_text(encoding='utf-8'))
        existente = ja_no_canal(tk, meta['titulo'])
        if existente:
            print('JÁ NO CANAL', ep, existente)
            vid = existente
        else:
            try:
                descricao = baixar(ep, 'descricao.txt', tmp).read_text(encoding='utf-8')
            except Exception:   # noqa: BLE001
                descricao = meta['descricao']
            tags = meta.get('tags') or []
            if isinstance(tags, str):
                tags = [t.strip(" '[]") for t in tags.split(',')]
            corpo = {'snippet': {'title': meta['titulo'], 'description': descricao[:5000], 'tags': tags[:15],
                                 'categoryId': '22', 'defaultLanguage': 'pt-BR', 'defaultAudioLanguage': 'pt-BR'},
                     'status': {'privacyStatus': 'private', 'publishAt': quando, 'selfDeclaredMadeForKids': False,
                                'containsSyntheticMedia': True, 'embeddable': True, 'license': 'youtube'}}
            arq = baixar(ep, 'video_1080p.mp4', tmp)
            vid = youtube.enviar_video(tk, arq, corpo)
            print('ENVIADO', ep, vid, quando)
    p = RAIZ / 'docs' / 'calendario_lancamento.json'
    cal = json.loads(p.read_text(encoding='utf-8'))
    dia = (metricas.datetime.fromisoformat(quando.replace('Z', '+00:00')) - metricas.timedelta(hours=3)).date().isoformat()
    item = next((c for c in cal if c['episodio'] == ep), None)
    if item is None:
        item = {'episodio': ep}
        cal.append(item)
    item.update({'data': dia, 'youtube_video_id': vid, 'titulo': meta['titulo']})
    # O ID fica gravado assim que o envio termina. Miniatura, legenda, rótulo e playlist vêm depois e, se falharem, o
    # item fica com incompleto = true: a próxima execução completa sem subir o vídeo de novo (S10-08, S17-22).
    # Num reenvio de item completo não mexe: a miniatura pode estar na rotação do T1.
    if not existente or item.get('incompleto'):
        r = subprocess.run([sys.executable, str(RAIZ / 'scripts' / 'completar_envio.py'), ep, vid, 'longo'])
        if r.returncode:
            item['incompleto'] = True
            print(f'AVISO: {ep} subiu ({vid}), mas miniatura, legenda ou rótulo falhou; a próxima execução completa')
        else:
            item.pop('incompleto', None)
    diferencas = youtube.conferir_agendamento(tk, vid, quando)
    if diferencas:
        print(f'AVISO: {ep} ({vid}) não ficou como pedido: ' + '; '.join(diferencas))
        item['conferir'] = diferencas
    else:
        item.pop('conferir', None)
    if not item.get('facebook_video_id'):
        fb = facebook_agendado(ep, meta, quando)
        if fb:
            item.update({'facebook_video_id': fb, 'facebook_data': dia})
    cal.sort(key=lambda c: c.get('data') or '')
    p.write_text(json.dumps(cal, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(json.dumps(item, ensure_ascii=False))
    if item.get('incompleto') or item.get('conferir'):
        print('::warning::longo no canal com pendência; ver o calendário')


def facebook_agendado(ep: str, meta: dict, quando: str, envio=None, baixar_=None) -> str | None:
    """O mesmo longo na Página, agendado para a mesma hora (11/12/2026: tudo publica sozinho). Sem credenciais da
    Meta, ou com erro, só avisa: o YouTube já saiu e não é desfeito por causa do Facebook."""
    pela_url = None
    if envio is None and os.environ.get('WINDSOR_API_KEY'):
        # 13/12: via de reserva enquanto a conta de desenvolvedor da Meta está travada. O vídeo vai por URL
        # temporária do release (o Windsor aceita até ~100 MB; o passo do workflow prepara video_1080p_windsor.mp4).
        from tronqueira import windsor
        from agenda_manual import url_assinada
        envio = windsor.Envio().video_facebook
        pela_url = lambda e, n, p: url_assinada(e, 'video_1080p_windsor.mp4', exato=True)   # noqa: E731
    elif envio is None:
        if not all(os.environ.get(k) for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_APP_ID')):
            print('Facebook: sem credenciais da Meta nem chave do Windsor, longo não agendado na Página')
            return None
        from tronqueira import meta as meta_api
        envio = meta_api.video_facebook
    baixar_ = baixar_ or pela_url or baixar
    alvo = metricas.datetime.fromisoformat(quando.replace('Z', '+00:00'))
    if (alvo - metricas.datetime.now(metricas.timezone.utc)).total_seconds() < 15 * 60:
        print('Facebook: estreia perto demais para agendar (mínimo de 10 min); fica para a conferência')
        return None
    descricao = '\n'.join(l for l in (meta.get('descricao') or '').splitlines()
                          if 'youtube.com' not in l and 'youtu.be' not in l)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            arq = baixar_(ep, 'video_1080p.mp4', Path(tmp))
            fb = envio(arq, meta['titulo'], descricao, agendar_em=int(alvo.timestamp()))
        print('FACEBOOK AGENDADO', ep, fb, quando)
        return str(fb)
    except Exception as e:   # noqa: BLE001
        print(f'Facebook: falhou ({type(e).__name__}: {e}); o YouTube segue agendado')
        return None


if __name__ == '__main__':
    main()
