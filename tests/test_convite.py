import json
import sqlite3

import pytest

from tronqueira import convite, cortes, montagem
from tronqueira.roteiro import FECHAMENTO_FIXO


def bloco(ordem, ato, funcao='conflito', **tela):
    return {'ordem': ordem, 'ato': ato, 'funcao': funcao, 'narracao': f'Narração do bloco {ordem}.',
            'tela': {'imagem': f'cena {ordem}', 'movimento': 'zoom_in', 'legenda': 'Recife', **tela},
            'som': {'ambiente': 'noite', 'efeito': 'porta'}, 'fontes': ['CLM-1']}


def roteiro(ep='EP-0040', categoria='Itã documentado'):
    bs = [bloco(i, 1 if i < 4 else 2 if i < 8 else 3) for i in range(1, 11)]
    bs[-1]['narracao'] = f'Fim. {FECHAMENTO_FIXO}'
    return {'episode_id': ep, 'categoria': categoria, 'blocos': bs}


def test_convite_abre_o_ato_2_e_pergunta_fecha_o_video():
    r = convite.inserir(roteiro())
    bs = r['blocos']
    assert [b['ordem'] for b in bs] == list(range(1, 13))
    assert bs[3]['funcao'] == 'convite' and bs[3]['ato'] == 2 and bs[2]['ato'] == 1
    assert bs[-1]['funcao'] == 'pergunta' and bs[-2]['narracao'].endswith(FECHAMENTO_FIXO)
    assert 'inscreve no canal' in bs[3]['narracao'] and 'nos comentários' in bs[-1]['narracao']
    # usa a imagem do bloco anterior, sem legenda, fonte nem efeito herdados
    origem = montagem.origem_da_imagem(bs)
    assert origem[4] == 3 and origem[12] == 11
    assert 'legenda' not in bs[3]['tela'] and bs[3]['fontes'] == [] and bs[3]['som'] == {'ambiente': 'noite', 'efeito': None}


def test_inserir_duas_vezes_nao_repete_o_pedido_nem_mexe_no_original():
    rot = roteiro()
    r = convite.inserir(rot)
    assert convite.inserir(r) is r and len(rot['blocos']) == 10 and 'legenda' in rot['blocos'][2]['tela']


def test_ficcao_nao_pergunta_como_a_casa_conta():
    for n in range(40, 46):
        assert 'na sua casa' not in convite.inserir(roteiro(f'EP-{n:04d}', 'Ficção com entidade'))['blocos'][-1]['narracao']
    assert len({convite.inserir(roteiro(f'EP-{n:04d}'))['blocos'][3]['narracao'] for n in range(40, 46)}) == 3


def test_frases_do_canal_cabem_na_regra_das_redes():
    for t in convite.CONVITES + convite.PERGUNTAS + convite.PERGUNTAS_FICCAO:
        assert 18 <= len(t.split()) <= 32 and 'youtube' not in t.lower()


def banco(ok):
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.execute('CREATE TABLE script_versions (script_id, episode_id, version, body_json, gate_result)')
    con.execute('INSERT INTO script_versions VALUES (?,?,?,?,?)',
                ('EP-0040-R1', 'EP-0040', 1, json.dumps(roteiro()), json.dumps({'ok': ok})))
    return con


def test_aplicar_grava_so_na_versao_aprovada_e_uma_vez():
    con = banco(True)
    assert convite.aplicar(con, 'EP-0040') and not convite.aplicar(con, 'EP-0040')
    assert len(json.loads(con.execute('SELECT body_json FROM script_versions').fetchone()[0])['blocos']) == 12
    assert not convite.aplicar(banco(False), 'EP-0040')


@pytest.mark.parametrize('ini,fim,passa', [(1, 3, True), (3, 5, False), (5, 8, True), (10, 12, False)])
def test_corte_nunca_leva_o_pedido(ini, fim, passa):
    rot = convite.inserir(roteiro())
    tl = {'cenas': [{'inicio': 20.0 * k, 'duracao_s': 20.0} for k in range(12)]}
    c = {'bloco_inicial': ini, 'bloco_final': fim, 'capa': ['A PORTEIRA', 'FECHOU']}
    assert not any('pedido' in e for e in cortes.checar([c], rot, tl)) == passa
    assert {b['bloco'] for b in cortes.blocos_com_tempo(rot, tl)} == set(range(1, 12)) - {4}
    curto = cortes.ajustar({'bloco_inicial': 3, 'bloco_final': 3}, rot, tl)      # esticar o corte para antes do pedido
    assert curto['bloco_final'] == 3
