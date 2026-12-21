"""Episódios que já estrearam no YouTube e ainda não têm o áudio do podcast publicado (21/12/2026).

Desde 13/12 a produção roda no motor e o áudio do podcast parou: a rotina que copiava o mp3 para o site foi desligada
e o audio_podcast.yml só existe no repositório dos dados. Agora o motor extrai o áudio depois da estreia e o deixa num
release público `podcast-EP-XXXX` (o vídeo já é público nessa hora); o site baixa de lá ao gerar o feed.

    podcast_pendentes.py docs/calendario_lancamento.json DONO/MOTOR [--agora ISO]   → um EP por linha
"""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

SITE = 'historias-da-tronqueira/historias-da-tronqueira.github.io'
ESTREIA_UTC = 22          # 19h em Brasília, a mesma regra do feed (ferramentas/gerar_podcast.py no site)
PRIMEIRO = 'EP-0013'      # os anteriores entraram no feed pela rotina antiga


def estreados(calendario: list, agora: datetime) -> list:
    out = []
    for c in calendario:
        ep, data = c.get('episodio', ''), str(c.get('data') or '')[:10]
        if not (ep >= PRIMEIRO and data and c.get('youtube_video_id')):
            continue
        if datetime.fromisoformat(data).replace(hour=ESTREIA_UTC, tzinfo=timezone.utc) <= agora:
            out.append(ep)
    return sorted(set(out))


def existe(caminho: str) -> bool:
    return subprocess.run(['gh', 'api', caminho, '--silent'], capture_output=True).returncode == 0


def pendentes(calendario: list, motor: str, agora: datetime, existe=existe) -> list:
    return [ep for ep in estreados(calendario, agora)
            if not existe(f'repos/{SITE}/contents/podcast/audio/{ep}.mp3')
            and not existe(f'repos/{motor}/releases/tags/podcast-{ep}')]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('calendario')
    a.add_argument('motor')
    a.add_argument('--agora')
    args = a.parse_args()
    agora = datetime.fromisoformat(args.agora) if args.agora else datetime.now(timezone.utc)
    for ep in pendentes(json.loads(Path(args.calendario).read_text(encoding='utf-8')), args.motor, agora):
        print(ep)


if __name__ == '__main__':
    main()
