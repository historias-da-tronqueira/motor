import importlib.util
from datetime import date
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('am', Path(__file__).resolve().parents[1] / 'scripts' / 'agenda_manual.py')
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)


def _itens():
    return [{'episodio': 'EP-0011', 'n': 3, 'titulo': 'A #shorts', 'dia': '2026-12-12', 'hora': '12:00', 'youtube': 'no_canal'},
            {'episodio': 'EP-0011', 'n': 4, 'titulo': 'B #shorts', 'dia': '2026-12-12', 'hora': '18:00', 'youtube': 'metricool',
             'youtube_metricool_id': None},
            {'episodio': 'EP-0012', 'n': 1, 'titulo': 'C #shorts', 'dia': '2026-12-15', 'hora': '12:00', 'youtube': 'metricool',
             'youtube_metricool_id': None}]


def test_janela_de_tres_dias_com_horario_das_redes_e_youtube_pendente():
    j = am.janela(_itens(), date(2026, 12, 12))
    assert [(i['n'], i['hora_redes'], i['precisa_youtube']) for i in j] == [(3, '12:05', False), (4, '18:05', True)]
    assert j[1]['titulo_sem_shorts'] == 'B'


def test_marcar_nao_duplica_youtube():
    itens = _itens()
    am.marcar(itens, 'EP-0011', 4, '999')
    assert am.janela(itens, date(2026, 12, 12))[1]['precisa_youtube'] is False
    am.marcar(itens, 'EP-0011', 4, '999')          # repetir o mesmo id é inofensivo
    with pytest.raises(SystemExit):
        am.marcar(itens, 'EP-0011', 4, '1000')     # outro id para o mesmo corte: duplicaria
    with pytest.raises(SystemExit):
        am.marcar(itens, 'EP-0011', 3, '1')        # já está no canal pelo envio antigo


def test_proximas_vagas_seguem_12h_e_18h_depois_do_ultimo_dia():
    assert am.proximas_vagas(_itens(), 3) == [('2026-12-15', '18:00'), ('2026-12-16', '12:00'), ('2026-12-16', '18:00')]


def test_item_novo_usa_chave_titulo_e_descricao_do_publicador():
    it = am.item_novo(_itens(), 'EP-0012', 4, 'corte_4.mp4', 'Ela leu o nome', 'O preto-velho do asilo', 'pAORO5juby0')
    assert it['chave'] == 'tronqueira-ep-0012-c4' and it['titulo'] == 'Ela leu o nome #shorts'
    assert it['descricao'] == 'A história completa está no canal: O preto-velho do asilo\nAssista: https://youtu.be/pAORO5juby0'
    assert (it['dia'], it['hora'], it['youtube']) == ('2026-12-15', '18:00', 'metricool')
    with pytest.raises(SystemExit):
        am.item_novo([{**it}], 'EP-0012', 4, 'corte_4.mp4', 'x', 'y', None)
