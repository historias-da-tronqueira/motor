import json

from tronqueira import db, localizacao


def _video(vid='v1', privacidade='public', loc=None, publish_at=None):
    st = {'privacyStatus': privacidade}
    if publish_at:
        st['publishAt'] = publish_at
    return {'id': vid, 'snippet': {'title': 'Iansã e o búfalo', 'description': 'Fonte: Verger.'},
            'status': st, 'localizations': loc or {}}


RESPOSTA = {'es': {'title': 'Oyá y el búfalo', 'description': 'Fuente: Verger.'},
            'en': {'title': 'Oya and the buffalo', 'description': 'Source: Verger.'}}


def _chamar_ok(contador):
    def chamar(modelo, sistema, usuario, max_saida, temperatura=0.9):
        contador.append(1)
        return RESPOSTA, {'input_tokens': 500, 'output_tokens': 300}
    return chamar


def test_precisa_so_publico_ou_agendado_sem_as_duas():
    assert localizacao.precisa(_video())
    assert localizacao.precisa(_video(privacidade='private', publish_at='2026-12-01T22:00:00Z'))
    assert not localizacao.precisa(_video(privacidade='private'))
    assert localizacao.precisa(_video(loc={'es': RESPOSTA['es']}))
    assert not localizacao.precisa(_video(loc=RESPOSTA))


def test_valida_recusa_sinal_proibido_e_resposta_incompleta():
    assert localizacao.valida(RESPOSTA)
    ruim = json.loads(json.dumps(RESPOSTA))
    ruim['en']['title'] = '<Oya>'
    assert localizacao.valida(ruim) is None
    assert localizacao.valida({'es': RESPOSTA['es']}) is None


def test_traduz_uma_vez_e_reaproveita_a_resposta_paga():
    con = db.conectar(':memory:')
    chamadas = []
    v = _video()
    assert localizacao.traduzir(con, v, _chamar_ok(chamadas))['es']['title'] == 'Oyá y el búfalo'
    assert localizacao.traduzir(con, v, _chamar_ok(chamadas))['en']['title'] == 'Oya and the buffalo'
    assert len(chamadas) == 1


def test_rodar_aplica_e_preserva_localizacoes_existentes():
    con = db.conectar(':memory:')
    aplicados = []

    def get(url, params, tk):
        if url.endswith('/channels'):
            return {'items': [{'contentDetails': {'relatedPlaylists': {'uploads': 'UU1'}}}]}
        if url.endswith('/playlistItems'):
            return {'items': [{'contentDetails': {'videoId': 'v1'}}, {'contentDetails': {'videoId': 'v2'}}]}
        return {'items': [_video('v1'), _video('v2', loc=RESPOSTA)]}

    r = localizacao.rodar(con, 'tk', chamar=_chamar_ok([]), get=get,
                          aplicar_fn=lambda tk, v, t: aplicados.append(v['id']))
    assert aplicados == ['v1'] and r['falhas'] == []


def test_valida_aceita_resposta_aninhada_no_exemplo_de_formato():
    aninhada = {'formato_da_resposta': RESPOSTA}
    assert localizacao.valida(aninhada)['es']['title'] == 'Oyá y el búfalo'
    assert localizacao.valida({'es': {'title': '...', 'description': ''}, 'en': RESPOSTA['en']}) is None
