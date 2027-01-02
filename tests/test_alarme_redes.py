import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import alarme_redes as ar  # noqa: E402

AGORA = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)


def serie(*valores, horas=12):
    return [{'quando': AGORA - timedelta(hours=horas * i + 1), 'valor': v, 'texto': f't{i}'} for i, v in enumerate(valores)]


def banco(posts=(), fila=(), dia='2027-01-05'):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE metricas_redes (plataforma, post_id, dia, publicado_em, texto, dados)')
    con.execute('CREATE TABLE entregas_redes (metricool_id, rede, agendado_para, situacao)')
    for rede in ('facebook', 'tiktok'):
        for i, p in enumerate(posts):
            con.execute('INSERT INTO metricas_redes VALUES (?,?,?,?,?,?)', (
                rede, str(i), dia, p['quando'].isoformat(), 't', json.dumps({'views': p['valor']})))
    for rede, ate in fila:
        con.execute("INSERT INTO entregas_redes VALUES ('vidiq:x', ?, ?, 'pendente')", (rede, ate))
    return con


def test_zero_recente_nao_alarma_e_tres_zeros_maduros_alarmam():
    assert ar.avaliar('facebook', serie(0, 0, 0, 7), AGORA) == []          # os dois primeiros têm menos de 24 h
    assert 'zero views' in ar.avaliar('facebook', serie(0, 0, 0, 0, 0), AGORA)[0]
    assert ar.avaliar('facebook', serie(0, 0), AGORA) == []


def test_fotografia_tirada_cedo_nao_conta_como_zero():
    p = [{**x, 'lido': '2027-01-02'} for x in serie(0, 0, 0, 0, 0)]
    assert ar.avaliar('tiktok', p, AGORA) == []


def test_rede_parada():
    velho = [{'quando': AGORA - timedelta(hours=50), 'valor': 9, 'texto': ''}]
    assert 'nenhum post novo' in ar.avaliar('facebook', velho, AGORA, vigiar_parada=True)[0]
    assert ar.avaliar('tiktok', velho, AGORA) == []


def test_tudo_bem_nao_diz_nada_e_leitura_velha_nao_vira_zero():
    fila = (('tiktok', '2027-01-12T18:07:00-03:00'), ('threads', '2027-01-15T18:07:00-03:00'))
    bons = serie(5, 5, 5, 5)
    assert ar.tudo(banco(bons, fila), AGORA, bons) == []
    p = ar.tudo(banco(serie(0, 0, 0, 0, 0), fila, dia='2026-12-25'), AGORA, None)
    assert len(p) == 3 and 'sem leitura' in p[0] and 'zero' not in ' '.join(p) and 'leitura falhou' in p[2]


def test_fila_curta_do_vidiq():
    p = ar.estoque(banco(fila=(('tiktok', '2027-01-07T18:07:00-03:00'),)), AGORA)
    assert len(p) == 2 and 'até 07/01' in p[0] and 'nenhum dia' in p[1]


def test_data_da_meta():
    assert ar._data('2027-01-01T21:57:11+0000') == datetime(2027, 1, 1, 21, 57, 11, tzinfo=timezone.utc)
    assert ar._data('2026-12-29T21:07:01').tzinfo
