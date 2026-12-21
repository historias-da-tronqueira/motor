"""Dados de um episódio para o feed do podcast: título, descrição, data, duração e tamanho do mp3."""
import json
import subprocess
import sys
from pathlib import Path

ep, meta_arq, mp3 = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
meta = json.loads(meta_arq.read_text(encoding='utf-8'))
cal = json.loads((Path(__file__).resolve().parents[1] / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
item = next((c for c in cal if c.get('episodio') == ep), {})
dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(mp3)],
                           capture_output=True, text=True, check=True).stdout.strip())
print(json.dumps({'episodio': ep, 'titulo': meta['titulo'], 'descricao': meta['descricao'],
                  'data': item.get('data'), 'youtube': item.get('youtube_video_id'),
                  'duracao_s': round(dur), 'bytes': mp3.stat().st_size}, ensure_ascii=False, indent=1))
