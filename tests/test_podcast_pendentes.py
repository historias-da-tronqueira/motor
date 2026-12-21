"""Áudio do podcast: só depois da estreia, e só o que o site ainda não tem."""
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('podcast_pendentes', RAIZ / 'scripts' / 'podcast_pendentes.py')
pp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pp)

CAL = [{'episodio': 'EP-0005', 'data': '2026-12-01', 'youtube_video_id': 'a'},      # antes do EP-0013: rotina antiga
       {'episodio': 'EP-0031', 'data': '2026-12-23', 'youtube_video_id': 'b'},
       {'episodio': 'EP-0032', 'data': '2026-12-24', 'youtube_video_id': 'c'},
       {'episodio': 'EP-0033', 'data': '2026-12-20'}]                               # sem vídeo no YouTube


def test_so_entra_depois_das_19h_de_brasilia_do_dia_da_estreia():
    assert pp.estreados(CAL, datetime(2026, 12, 23, 21, 59, tzinfo=timezone.utc)) == []
    assert pp.estreados(CAL, datetime(2026, 12, 23, 22, 0, tzinfo=timezone.utc)) == ['EP-0031']


def test_pula_o_que_o_site_ou_o_release_ja_tem():
    tem = {'repos/x/motor/releases/tags/podcast-EP-0031'}
    r = pp.pendentes(CAL, 'x/motor', datetime(2026, 12, 25, tzinfo=timezone.utc), existe=lambda c: c in tem)
    assert r == ['EP-0032']


def test_workflow_so_publica_depois_da_estreia_e_sem_segredo_no_release():
    texto = (RAIZ / '.github' / 'workflows' / 'podcast_audio.yml').read_text(encoding='utf-8')
    assert 'podcast_pendentes.py' in texto and 'gh release create "podcast-$ep"' in texto
    criar = texto.split('gh release create', 1)[1].split('echo', 1)[0]
    assert 'metadados' not in criar and 'video_1080p' not in criar   # o release leva só o mp3 e os dados do feed
