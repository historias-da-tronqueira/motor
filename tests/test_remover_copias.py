import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from scripts.remover_copias import motivo_para_nao_apagar  # noqa: E402

AGORA = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def v(i, priv, quando=None, titulo='Corte #shorts', tags=('tronqueira-ep-0003-c4',)):
    st = {'privacyStatus': priv, **({'publishAt': quando} if quando else {})}
    return {'id': i, 'status': st, 'snippet': {'title': titulo, 'tags': list(tags)}}


def test_apaga_so_copia_agendada_de_short_ja_publico():
    original = v('A', 'public')
    copia = v('B', 'private', '2026-12-20T21:00:00Z')
    assert motivo_para_nao_apagar(copia, [original, copia], AGORA) is None
    assert motivo_para_nao_apagar(original, [original, copia], AGORA)          # o público nunca
    sozinho = v('C', 'private', '2026-12-21T15:00:00Z', titulo='Outro #shorts', tags=('tronqueira-ep-0009-c4',))
    assert motivo_para_nao_apagar(sozinho, [original, copia, sozinho], AGORA)  # sem original: fica
    passou = v('D', 'private', '2026-12-19T15:00:00Z')
    assert motivo_para_nao_apagar(passou, [original, passou], AGORA)          # já passou da estreia: fica
    sem_tag = v('E', 'public', tags=())
    copia2 = v('F', 'private', '2026-12-21T21:00:00Z', tags=('tronqueira-ep-0005-c4',))
    assert motivo_para_nao_apagar(copia2, [sem_tag, copia2], AGORA) is None    # original antigo sem tag, mesmo título
