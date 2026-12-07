"""Completa, pela API do próprio canal, um vídeo que subiu agendado por fora (Windsor): miniatura, legenda,
marcação de conteúdo sintético e playlist. O Windsor sobe e agenda, mas não faz nenhum desses quatro.

    completar_envio.py EP-0003 <video_id> longo
    completar_envio.py EP-0003 <video_id> corte

Lê os arquivos do release midia-<EP>. O status é relido e devolvido inteiro com containsSyntheticMedia=True,
para não apagar o agendamento (publishAt): o videos.update substitui a parte status toda."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import youtube  # noqa: E402
from tronqueira.publicacao import PLAYLIST_DA_LINHA  # noqa: E402

CAMPOS_STATUS = ('privacyStatus', 'publishAt', 'license', 'embeddable', 'publicStatsViewable', 'selfDeclaredMadeForKids')


def baixar(ep, nome, pasta):
    # -R: no motor público o diretório de trabalho é o repositório do código; as mídias moram no dos dados.
    from tronqueira.config import repo_dados
    subprocess.run(['gh', 'release', 'download', f'midia-{ep}', '-R', repo_dados(), '-p', nome, '-D', str(pasta),
                    '--clobber'], check=True)
    return Path(pasta) / nome


def status_sintetico(atual: dict) -> dict:
    st = {k: atual[k] for k in CAMPOS_STATUS if k in atual}
    st['containsSyntheticMedia'] = True
    st['selfDeclaredMadeForKids'] = False
    return st


def main():
    ep, vid, tipo = sys.argv[1], sys.argv[2], sys.argv[3]
    import requests
    tk = youtube.token_do_canal()
    h = {'Authorization': f'Bearer {tk}'}
    v = requests.get(f'{youtube.API}/videos', params={'part': 'status,snippet', 'id': vid}, headers=h, timeout=60).json()
    if not v.get('items'):
        raise SystemExit(f'vídeo {vid} não está neste canal')
    atual = v['items'][0]['status']
    print('status antes:', json.dumps(atual))
    with tempfile.TemporaryDirectory() as tmp:
        if tipo == 'longo':
            meta = json.loads(baixar(ep, 'metadados.json', tmp).read_text(encoding='utf-8'))
            youtube.enviar_miniatura(tk, vid, baixar(ep, meta['thumbnails'][0], tmp))
            print('miniatura ok')
            try:
                youtube.enviar_legenda(tk, vid, baixar(ep, meta.get('legenda', 'legendas.srt'), tmp))
                print('legenda ok')
            except requests.HTTPError as e:
                print('legenda falhou:', e.response.status_code, e.response.text[:300])
            titulo = PLAYLIST_DA_LINHA.get(meta.get('linha'))
            if titulo:
                pls = youtube.get(f'{youtube.API}/playlists', {'part': 'snippet', 'mine': 'true', 'maxResults': 50}, tk)
                pid = next((p['id'] for p in pls.get('items', []) if p['snippet']['title'] == titulo), None)
                if pid:
                    r = requests.post(f'{youtube.API}/playlistItems', params={'part': 'snippet'}, timeout=60,
                                      headers={**h, 'Content-Type': 'application/json'},
                                      json={'snippet': {'playlistId': pid, 'resourceId': {'kind': 'youtube#video', 'videoId': vid}}})
                    print('playlist', titulo, r.status_code)
    ok = youtube.garantir_sintetico(tk, vid, {'status': status_sintetico(atual)})
    depois = requests.get(f'{youtube.API}/videos', params={'part': 'status', 'id': vid}, headers=h, timeout=60).json()
    print('sintético:', ok, '| status depois:', json.dumps(depois['items'][0]['status']))


if __name__ == '__main__':
    main()
