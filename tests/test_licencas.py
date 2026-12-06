"""Licença por arquivo (auditoria S06-17): nenhum som ou trilha entra sem crédito CC0 e registro com o mesmo hash."""
import json

from tronqueira import licencas as L


def test_todo_arquivo_do_repositorio_tem_credito_cc0_e_registro():
    assert L.verificar() == []


def test_arquivo_sem_registro_ou_alterado_e_apontado():
    reg = json.loads(L.REGISTRO.read_text(encoding='utf-8'))
    um = sorted(reg)[0]
    sem = {k: v for k, v in reg.items() if k != um}
    assert any('fora de data/licencas_ativos.json' in e for e in L.verificar(sem))
    mudado = {**reg, um: {**reg[um], 'sha256': '0' * 64}}
    assert any('sha256 diferente' in e for e in L.verificar(mudado))
    fantasma = {**reg, 'assets/sons/efeito/nao_existe.mp3': {}}
    assert any('não existe mais' in e for e in L.verificar(fantasma))


def test_conferencia_na_fonte_marca_licenca_trocada_e_som_removido():
    reg = {'a.mp3': {'freesound_id': 1}, 'b.mp3': {'freesound_id': 2}, 'c.mp3': {'freesound_id': 3}, 'd.mp3': {}}
    respostas = {1: {'license': 'http://creativecommons.org/publicdomain/zero/1.0/'},
                 2: {'license': 'http://creativecommons.org/licenses/by-nc/4.0/'}, 3: None}
    r = L.conferir_na_fonte(reg, respostas.get, '2026-12-05')
    assert [r[k].get('situacao_na_fonte') for k in ('a.mp3', 'b.mp3', 'c.mp3', 'd.mp3')] == \
        ['ok', 'licenca_diferente', 'removido_da_fonte', None]
    assert r['a.mp3']['conferido_em'] == '2026-12-05' and 'conferido_em' not in r['d.mp3']


def test_so_cc0_e_aceita():
    assert L._cc0('http://creativecommons.org/publicdomain/zero/1.0/') and L._cc0('https://creativecommons.org/publicdomain/zero/1.0/')
    assert not L._cc0('http://creativecommons.org/licenses/by/4.0/') and not L._cc0(None)
