"""O porteiro do Metricool nunca libera: não há contador oficial, e a leitura só prova que acabou (revisões de 25/12/2026)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tronqueira import cotas as C

RAIZ = Path(__file__).resolve().parents[1]
MARCA = '8411726'
LIMITE = 'You have reached your Metricool account limit.'
CONSUMO = {'marca': MARCA, 'fuso': 'America/Sao_Paulo', 'publicados': [{'id': 10, 'em': '2026-12-05T12:05:00', 'redes': ['threads', 'tiktok']},
                                          {'id': 11, 'em': '2026-12-05T15:31:00', 'redes': ['instagram']}]}


def post(i, quando, redes, status='PUBLISHED', detalhe=None, draft=False):
    idn = {'id': 'x1', 'publicUrl': 'https://x'} if status == 'PUBLISHED' else {}
    return {'id': i, 'draft': draft, 'publicationDate': {'dateTime': quando, 'timezone': 'America/Sao_Paulo'},
            'providers': [{'network': r, 'status': status, 'detailedStatus': detalhe, **idn} for r in redes]}


TESTEMUNHAS = [post(10, '2026-12-05T12:05:00', ['tiktok', 'threads']), post(11, '2026-12-05T15:31:00', ['instagram'])]


def publicados(n, inicio=100):
    return [post(inicio + i, f'2027-01-{i % 9 + 1:02d}T12:05:00', ['pinterest']) for i in range(n)]


def rodar(tmp_path, *leituras, quantos=1, para='2027-01-20T12:00', marca=MARCA, consumo=CONSUMO, velha=False,
          agora='2027-01-11T12:00:00-03:00'):
    """leituras: (resposta, de, ate). Devolve (código, resposta do porteiro)."""
    (tmp_path / 'c.json').write_text(json.dumps(consumo))
    cmd = [sys.executable, str(RAIZ / 'scripts' / 'cota_metricool.py'), '--marca', marca, '--para', para, '--quantos',
           str(quantos), '--agora', agora, '--consumo', str(tmp_path / 'c.json')]
    for k, (resposta, de, ate) in enumerate(leituras):
        arq = tmp_path / f'r{k}.json'
        arq.write_text(resposta if isinstance(resposta, str) else json.dumps(resposta))
        if velha:
            os.utime(arq, (0, 0))
        cmd += ['--leitura', str(arq), de, ate]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def tudo(posts, **k):
    return ({'data': TESTEMUNHAS + posts, **k}, '2026-12-05', '2027-01-31')


def recusa(r, trecho=''):
    assert r[0] == 3 and r[1]['estado'] == 'QUOTA_UNKNOWN' and not r[1]['permitido'], r
    assert trecho in r[1]['motivo'], r[1]['motivo']


SEM_CONTADOR = 'sem contador oficial'


def test_leitura_perfeita_com_mes_vazio_tambem_nao_libera(tmp_path):
    recusa(rodar(tmp_path, tudo([])), SEM_CONTADOR)


# --- as três provas da segunda revisão: todas saíam com permitido=True e 18 vagas na versão 96cfb9d ---

REAL = json.loads((RAIZ / 'data' / 'metricool_consumo.json').read_text(encoding='utf-8'))
REAIS = [post(c['id'], c['em'], c['redes']) for c in REAL['publicados']]
DEZ = ('2026-11-27', '2026-12-31')


def real(tmp_path, *leituras, para):
    return rodar(tmp_path, *leituras, para=para, consumo=REAL, agora='2026-12-25T22:30:00-03:00')


def test_a_testemunhas_com_a_data_deslocada_para_novembro(tmp_path):
    movidas = [{**p, 'publicationDate': {**p['publicationDate'], 'dateTime': '2026-11-30T12:00:00'}} for p in REAIS]
    recusa(real(tmp_path, ({'data': movidas}, *DEZ), para='2026-12-28T12:00'), 'mas a leitura diz 2026-11-30')


def test_a_basta_uma_testemunha_um_minuto_fora(tmp_path):
    um = {**REAIS[-1], 'publicationDate': {**REAIS[-1]['publicationDate'], 'dateTime': '2026-12-05T00:01:00'}}
    recusa(real(tmp_path, ({'data': REAIS[:-1] + [um]}, *DEZ), para='2026-12-28T12:00'), 'mas a leitura diz')


def test_b_testemunhas_publicadas_marcadas_como_rascunho(tmp_path):
    rascunhos = [{**p, 'draft': True} for p in REAIS]
    recusa(real(tmp_path, ({'data': rascunhos}, *DEZ), para='2026-12-28T12:00'), 'é rascunho')
    recusa(real(tmp_path, ({'data': REAIS[:-1] + rascunhos[-1:]}, *DEZ), para='2026-12-28T12:00'), 'é rascunho')


def test_c_testemunhas_de_dezembro_nao_provam_janeiro_vazio(tmp_path):
    jan = ({'data': []}, '2027-01-01', '2027-01-31')
    recusa(real(tmp_path, ({'data': REAIS}, *DEZ), jan, para='2027-01-20T12:00'), SEM_CONTADOR)


def test_dezembro_real_e_reconhecido_como_esgotado(tmp_path):
    codigo, r = real(tmp_path, ({'data': REAIS}, *DEZ), para='2026-12-28T12:00')
    assert (codigo, r['estado'], r['publicados_lidos']) == (3, 'QUOTA_BLOCKED', 32)      # 30 + 2 da noite de 30/11, já dezembro em Madri


def test_nenhuma_fila_libera():
    for n in range(25):
        for st in ('PUBLISHED', 'PENDING', 'ERROR'):
            posts = [post(i, '2027-01-10T12:05:00', ['pinterest'], st) for i in range(n)]
            for quando in ('2026-12-31T22:00', '2027-01-20T12:00'):
                r = C.avaliar(posts, C.datetime.fromisoformat(quando).replace(tzinfo=C.FUSO))
                assert r['permitido'] is False and r['estado'] in (C.QUOTA_BLOCKED, C.QUOTA_UNKNOWN)
                assert 'saldo' not in r


def test_rascunho_de_verdade_nao_ocupa_vaga_nem_invalida(tmp_path):
    codigo, r = rodar(tmp_path, tudo([post(70, '2027-01-05T12:00:00', ['facebook'], 'PENDING', draft=True)]))
    assert codigo == 3 and r['na_fila_lidos'] == 0 and SEM_CONTADOR in r['motivo']


def test_leitura_pedida_em_outro_fuso(tmp_path):
    # 05/12 12:05 em Brasília é 16:05 em Madri: o mesmo instante, mas a resposta não é a do fuso pedido
    m = {**TESTEMUNHAS[0], 'publicationDate': {'dateTime': '2026-12-05T16:05:00', 'timezone': 'Europe/Madrid'}}
    recusa(rodar(tmp_path, ({'data': [m, TESTEMUNHAS[1]]}, '2026-12-05', '2027-01-31')), 'fuso')


def test_periodo_invertido(tmp_path):
    recusa(rodar(tmp_path, ({'data': []}, '2027-01-31', '2026-12-05')), 'invertido')


def test_conector_so_de_fila_vazio_com_20_ja_publicados(tmp_path):
    recusa(rodar(tmp_path, ({'data': []}, '2026-12-05', '2027-01-31')), 'não traz o histórico')
    recusa(rodar(tmp_path, ({'data': []}, '2026-12-31', '2027-01-31')), 'leia de 2026-12-05')


def test_conector_so_de_fila_com_um_pendente_e_19_omitidos(tmp_path):
    fila = [post(50, '2027-01-21T12:05:00', ['pinterest'], 'PENDING')]
    recusa(rodar(tmp_path, ({'data': fila}, '2026-12-05', '2027-01-31'), quantos=2), 'não traz o histórico')


def test_20_publicados_que_vieram_na_leitura(tmp_path):
    codigo, r = rodar(tmp_path, tudo(publicados(20)))
    assert (codigo, r['estado'], r['publicados_lidos']) == (3, 'QUOTA_BLOCKED', 20)


def test_19_publicados_mais_2_destinos(tmp_path):
    codigo, r = rodar(tmp_path, tudo(publicados(19)), quantos=2)
    assert (codigo, r['estado'], r['reabre_em']) == (3, 'QUOTA_BLOCKED', '2027-02-01T00:00:00-03:00')


def test_publicado_do_mes_registrado_e_ausente_da_leitura(tmp_path):
    c = {**CONSUMO, 'publicados': CONSUMO['publicados'] + [{'id': 99, 'em': '2027-01-03T20:30:00', 'redes': ['pinterest']}]}
    recusa(rodar(tmp_path, tudo([]), consumo=c), 'post 99')


def test_testemunha_so_em_uma_das_redes_ou_ainda_pendente(tmp_path):
    for t in (post(10, '2026-12-05T12:05:00', ['tiktok']), post(10, '2026-12-05T12:05:00', ['tiktok', 'threads'], 'PENDING')):
        recusa(rodar(tmp_path, ({'data': [t, TESTEMUNHAS[1]]}, '2026-12-05', '2027-01-31')), 'post 10')


@pytest.mark.parametrize('extra', [{'nextCursor': 'abc'}, {'nextCursor': None}, {'hasMore': True}, {'total': 60},
                                   {'page': 1}, {'error': 'x'}])
def test_pagina_ou_campo_desconhecido_no_envelope(tmp_path, extra):
    recusa(rodar(tmp_path, tudo([], **extra)), 'pode ser erro, página')


def test_leitura_grande_demais_para_ter_sido_provada(tmp_path):
    muitos = [post(200 + i, '2027-01-10T12:05:00', ['pinterest'], 'PENDING') for i in range(48)]
    recusa(rodar(tmp_path, tudo(muitos)), 'períodos menores')


def test_leituras_divididas_precisam_se_encostar_e_nao_repetir(tmp_path):
    dez, jan = ({'data': TESTEMUNHAS}, '2026-12-05', '2026-12-31'), ({'data': []}, '2027-01-01', '2027-01-31')
    recusa(rodar(tmp_path, jan, dez), SEM_CONTADOR)          # aceita como leitura; sem contador, não libera
    recusa(rodar(tmp_path, dez, ({'data': []}, '2027-01-02', '2027-01-31')), 'não se encostam')
    recusa(rodar(tmp_path, dez), 'leia de')
    recusa(rodar(tmp_path, jan), 'leia de')
    recusa(rodar(tmp_path, dez, ({'data': TESTEMUNHAS}, '2026-12-05', '2027-01-31')), 'duas vezes')


def test_erro_de_cota_na_leitura(tmp_path):
    e = post(60, '2027-01-08T20:30:00', ['pinterest'], 'ERROR', LIMITE)
    codigo, r = rodar(tmp_path, tudo([e]))
    assert (codigo, r['estado']) == (3, 'QUOTA_BLOCKED') and r['erro_de_cota_em'].startswith('2027-01-08')


@pytest.mark.parametrize('ruim', [
    {'id': 7}, 'texto', None,
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'id': '7'},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'providers': []},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'providers': [{}]},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'providers': [{'network': 'tiktok'}]},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'publicationDate': {'dateTime': '2027-01-08T20:30:00'}},
    post(7, 'ontem', ['tiktok']),
    post(7, '2027-02-08T20:30:00', ['tiktok']),
    {k: v for k, v in post(7, '2027-01-08T20:30:00', ['tiktok']).items() if k != 'draft'},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'draft': 'false'},
    {**post(7, '2027-01-08T20:30:00', ['tiktok']), 'id': True},
    post(7, '2027-01-08T20:30:00Z', ['tiktok']),
    post(7, '2027-01-08T20:30:00-05:00', ['tiktok']),
    post(7, '2027-01-08', ['tiktok']),
    post(7, '2027-01-08T20:30:00', ['tiktok', 'tiktok']),
    post(7, '2027-01-08T20:30:00', ['tiktok'], 'published'),
    post(7, '2027-01-08T20:30:00', ['tiktok'], 'PUBLISHING'),
])
def test_post_fora_do_formato_ou_do_periodo(tmp_path, ruim):
    recusa(rodar(tmp_path, tudo([ruim])))


@pytest.mark.parametrize('troca, trecho', [
    (dict(quando='2027-01-15T12:00:00'), 'antes da hora'),                                  # publicado no futuro
    (dict(quando='2027-01-15T12:00:00', status='ERROR'), 'antes da hora'),
    (dict(status='PENDING'), 'ainda diz PENDING'),                                          # venceu sem resposta
])
def test_estado_que_nao_combina_com_a_hora(tmp_path, troca, trecho):
    recusa(rodar(tmp_path, tudo([post(**{'i': 7, 'quando': '2027-01-08T12:00:00', 'redes': ['tiktok'], **troca})])), trecho)


def test_estado_que_nao_combina_com_o_id_da_rede(tmp_path):
    sem_id, com_id = post(7, '2027-01-08T12:00:00', ['tiktok']), post(7, '2027-01-08T12:00:00', ['tiktok'], 'ERROR')
    del sem_id['providers'][0]['id'], sem_id['providers'][0]['publicUrl']
    com_id['providers'][0]['id'] = 'x1'
    for p in (sem_id, com_id):
        recusa(rodar(tmp_path, tudo([p])), 'ID da rede não combina')


@pytest.mark.parametrize('resposta', ['[]', '{}', '{"data": null}', 'não é json', 'null', '{"erro": "x"}'])
def test_resposta_sem_o_envelope(tmp_path, resposta):
    recusa(rodar(tmp_path, (resposta, '2026-12-05', '2027-01-31')))


def test_sem_registro_de_consumo_ou_de_outra_marca(tmp_path):
    for c in ({}, [], {'marca': MARCA, 'publicados': []}, {'marca': MARCA}):
        recusa(rodar(tmp_path, tudo([]), consumo=c), 'registro de consumo')
    recusa(rodar(tmp_path, tudo([]), marca='999'), 'marca')


def test_leitura_velha(tmp_path):
    recusa(rodar(tmp_path, tudo([]), velha=True), 'mais de 1 hora')


def test_registro_real_de_consumo_esta_no_formato():
    d = json.loads((RAIZ / 'data' / 'metricool_consumo.json').read_text(encoding='utf-8'))
    dez = [p for p in d['publicados'] if p['em'].startswith('2026-12')]
    assert d['marca'] == MARCA and len({p['id'] for p in d['publicados']}) == len(d['publicados'])
    assert len(dez) == 20 and sum(len(p['redes']) for p in dez) == 30
