import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import metricas as m  # noqa: E402


def test_t6_separa_por_duracao_e_ignora_o_que_veio_antes():
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE videos_canal (video_id, titulo, publicado_em, duracao_s, short)')
    con.execute('CREATE TABLE metricas_video (video_id, marco, coletado_em, dados)')
    assert 'Sem Shorts' in m.relatorio_duracao(con)
    for vid, dia, dur, views in (('a', '2027-01-04', 32, 300), ('b', '2027-01-04', 75, 100), ('c', '2026-12-01', 40, 9999)):
        con.execute('INSERT INTO videos_canal VALUES (?,?,?,?,1)', (vid, vid, dia + 'T15:00:00Z', dur))
        con.execute("INSERT INTO metricas_video VALUES (?,'D+7','',?)",
                    (vid, json.dumps({'views': views, 'averageViewPercentage': 80, 'subscribersGained': 1})))
    md = m.relatorio_duracao(con)
    assert '30 a 45 s: 1 Shorts, mediana de 300 views, 80% assistido, 1 inscritos' in md
    assert 'formato atual: 1 Shorts, mediana de 100 views' in md
