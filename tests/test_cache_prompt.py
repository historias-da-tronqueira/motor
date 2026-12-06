"""Cache de prompt da Anthropic: mesmo texto enviado, custo de cada parte da entrada no preço certo."""
import json

from tronqueira import modelos, roteiro


def test_trecho_fixo_gera_o_mesmo_texto_do_json_unido():
    fixo, var = {'dossie': {'a': 'ç'}, 'escaleta': [1, 2]}, {'tarefa': 'ato 2', 'ato': 2}
    t = modelos.json_com_trecho_fixo(fixo, var)
    assert t == json.dumps({**fixo, **var}, ensure_ascii=False) and json.loads(t)['ato'] == 2
    assert t[:t.fixo_ate].endswith(', ') and t[t.fixo_ate:].startswith('"tarefa"')


def test_atos_compartilham_o_mesmo_trecho_fixo(monkeypatch):
    monkeypatch.setattr(roteiro, 'carregar_catalogo', lambda: {'ambiente': {'mata': {'descricao': 'noite'}},
                                                                'efeito': {'vela': {'descricao': 'fósforo'}}})
    dossie, esc = {'categoria': 'itã', 'premissa': 'x'}, {'atos': ['a', 'b', 'c']}
    s1, u1 = roteiro.pedido_ato(dossie, esc, 1, 8)
    s3, u3 = roteiro.pedido_ato(dossie, esc, 3, 8, fim_anterior=['…'], erros=['e'], versao_anterior=[{'b': 1}])
    assert s1 == s3 and u1[:u1.fixo_ate] == u3[:u3.fixo_ate]
    d = json.loads(u3)
    assert d['tarefa'] == 'ato 3' and d['erros_a_corrigir'] == ['e'] and d['dossie'] == dossie


def test_corpo_da_anthropic_marca_sistema_e_trecho_fixo(monkeypatch):
    enviados = []

    def post(url, corpo, cab, **kw):
        enviados.append(corpo)
        return {'content': [{'type': 'text', 'text': '{"ok": 1}'}], 'stop_reason': 'end_turn',
                'usage': {'input_tokens': 10, 'output_tokens': 5}}

    monkeypatch.setattr(modelos, '_post', post)
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'x')
    u = modelos.json_com_trecho_fixo({'dossie': 'd'}, {'tarefa': 't'})
    modelos.chamar('claude-sonnet-5-5', 'guia', u, 100)
    c = enviados[0]
    assert c['system'][0]['cache_control'] == {'type': 'ephemeral'}
    blocos = c['messages'][0]['content']
    assert blocos[0]['cache_control'] == {'type': 'ephemeral'} and 'cache_control' not in blocos[1]
    assert blocos[0]['text'] + blocos[1]['text'] == u
    modelos.chamar('claude-sonnet-5-5', 'guia', 'texto comum', 100)          # sem trecho fixo: pedido como antes
    assert enviados[1]['system'] == 'guia\nResponda somente com um objeto JSON.'
    assert enviados[1]['messages'][0]['content'] == 'texto comum'


def test_custo_cobra_escrita_e_leitura_do_cache(monkeypatch):
    monkeypatch.setenv('CAMBIO_USD_BRL', '5.00')
    sem = modelos.custo_centavos('claude-sonnet-5-5', {'input_tokens': 100_000, 'output_tokens': 0})
    escrita = modelos.custo_centavos('claude-sonnet-5-5', {'input_tokens': 0, 'cache_creation_input_tokens': 100_000,
                                                           'output_tokens': 0})
    leitura = modelos.custo_centavos('claude-sonnet-5-5', {'input_tokens': 0, 'cache_read_input_tokens': 100_000,
                                                           'output_tokens': 0})
    assert (sem, escrita, leitura) == (100, 125, 5)      # US$ 0,20 / 0,25 / 0,01 a R$ 5,00
    assert modelos.tokens_de({'input_tokens': 1, 'cache_creation_input_tokens': 2, 'cache_read_input_tokens': 3,
                              'output_tokens': 4}) == (6, 4)
