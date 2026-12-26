"""Lote da Anthropic e do Gemini: metade do preço, mesmo pedido, retomada sem pagar duas vezes."""
import json

import pytest

from tronqueira import livro_caixa as lc
from tronqueira import midia, modelos, roteiro
from tronqueira.db import conectar


@pytest.fixture
def con(tmp_path):
    return conectar(str(tmp_path / 't.db'))


@pytest.fixture(autouse=True)
def chave(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'teste')
    monkeypatch.delenv('TRONQUEIRA_LOTE', raising=False)


MENSAGEM = {'content': [{'type': 'text', 'text': '{"ok": true}'}], 'stop_reason': 'end_turn',
            'usage': {'input_tokens': 1000, 'output_tokens': 1000}}


def _get_com(resultado, estados=('in_progress', 'ended')):
    fila = list(estados)

    def get(url, cab, texto=False, **_):
        if texto:
            return json.dumps({'custom_id': 'r1', 'result': resultado}) + '\n'
        return {'processing_status': fila.pop(0) if len(fila) > 1 else fila[0], 'results_url': 'https://r/1'}
    return get


def test_lote_devolve_o_mesmo_json_e_anota_o_id_antes_de_esperar():
    criados, anotados = [], []

    def post(url, corpo, cab, tentativas=None, **_):
        criados.append((url, corpo, tentativas))
        return {'id': 'msgbatch_1'}
    resp, uso = modelos.chamar_lote_claude('claude-sonnet-5-5', 'sis', 'usu', 100, ao_criar=anotados.append,
                                           post=post, get=_get_com({'type': 'succeeded', 'message': MENSAGEM}),
                                           dormir=lambda s: None)
    assert resp == {'ok': True} and uso['output_tokens'] == 1000
    assert anotados == ['msgbatch_1']
    url, corpo, tentativas = criados[0]
    assert url.endswith('/v1/messages/batches') and tentativas == 1          # criar lote nunca é repetido
    assert corpo['requests'][0]['params']['model'] == 'claude-sonnet-5-5'


def test_lote_custa_metade():
    uso = {'input_tokens': 1_000_000, 'output_tokens': 1_000_000}
    cheio, lote = modelos.custo_centavos('claude-sonnet-5-5', uso), modelos.custo_centavos('claude-sonnet-5-5', uso, lote=True)
    assert abs(lote * 2 - cheio) <= 1


@pytest.mark.parametrize('resultado', [{'type': 'expired'}, {'type': 'canceled'},
                                       {'type': 'errored', 'error': {'type': 'error',
                                                                     'error': {'type': 'invalid_request_error', 'message': 'x'}}}])
def test_resultado_sem_cobranca(resultado):
    with pytest.raises(lc.ErroNaoCobrado):
        modelos.chamar_lote_claude('claude-sonnet-5-5', 's', 'u', 10, lote_existente='b1', get=_get_com(resultado),
                                   dormir=lambda s: None)


def test_espera_estourada_vira_lote_pendente():
    with pytest.raises(modelos.LotePendente) as e:
        modelos.chamar_lote_claude('claude-sonnet-5-5', 's', 'u', 10, lote_existente='b9', espera_max_s=-1,
                                   get=_get_com({}, estados=('in_progress',)), dormir=lambda s: None)
    assert e.value.referencia == 'b9'


def test_roteiro_retoma_o_mesmo_lote_sem_pagar_de_novo(con, monkeypatch):
    chamadas = []

    def falso(modelo, sistema, usuario, max_saida, lote_existente=None, ao_criar=None, **_):
        chamadas.append(lote_existente)
        if lote_existente is None:
            ao_criar('msgbatch_7')
            raise modelos.LotePendente('msgbatch_7')
        return {'blocos': []}, {'input_tokens': 1000, 'output_tokens': 1000}
    monkeypatch.setattr(modelos, 'chamar_lote_claude', falso)
    with pytest.raises(modelos.LotePendente):
        roteiro._chamar(con, 'EP-0099:roteiro:v1:escaleta', 'claude-sonnet-5-5', 's', 'u', 100, modelos.chamar)
    row = con.execute("SELECT status, result_ref FROM operations WHERE op_id='EP-0099:roteiro:v1:escaleta'").fetchone()
    assert row['status'] == 'unknown' and row['result_ref'] == 'lote:msgbatch_7'
    assert roteiro._chamar(con, 'EP-0099:roteiro:v1:escaleta', 'claude-sonnet-5-5', 's', 'u', 100,
                           modelos.chamar) == {'blocos': []}
    assert chamadas == [None, 'msgbatch_7']                                   # o segundo só buscou o resultado
    custo = con.execute("SELECT cost_cents FROM cost_events WHERE op_id='EP-0099:roteiro:v1:escaleta'").fetchone()[0]
    assert custo == modelos.custo_centavos('claude-sonnet-5-5', {'input_tokens': 1000, 'output_tokens': 1000}, lote=True)


def test_sem_lote_quando_desligado_ou_em_teste(con, monkeypatch):
    monkeypatch.setattr(modelos, 'chamar_lote_claude', lambda *a, **k: pytest.fail('não devia usar lote'))
    falso = lambda m, s, u, x: ({'ok': 1}, {'input_tokens': 1, 'output_tokens': 1})
    assert roteiro._chamar(con, 'EP-0099:a', 'claude-sonnet-5-5', 's', 'u', 10, falso) == {'ok': 1}
    monkeypatch.setenv('TRONQUEIRA_LOTE', '0')
    monkeypatch.setattr(modelos, 'chamar', falso)
    assert roteiro._chamar(con, 'EP-0099:b', 'claude-sonnet-5-5', 's', 'u', 10, modelos.chamar) == {'ok': 1}


def test_operacao_incerta_sem_referencia_continua_travada(con):
    con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, created_at, updated_at) "
                "VALUES ('EP-0099:x', 'p', 'unknown', 1, 't', 't')")
    con.commit()
    with pytest.raises(lc.OperacaoIncerta):
        with lc.operacao(con, 'EP-0099:x', 'p', 1, retomavel=True):
            pass


def test_lote_de_imagens_ja_pago_nao_cria_outro(con, tmp_path):
    con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, cost_cents, result_ref, created_at, "
                "updated_at) VALUES ('EP-0099:imagens:lote', 'g', 'ok', 1, 1, 'batches/1', 't', 't')")
    con.commit()
    (tmp_path / 'b01.png').write_bytes(b'x')
    r = midia.gerar_imagens_lote(con, 'EP-0099', [{'ordem': 1}, {'ordem': 2}], 'x', tmp_path,
                                 post=lambda *a, **k: pytest.fail('criou outro lote'))
    assert list(r['imagens']) == [1]


def _job(*ordens):
    import base64, io
    from PIL import Image
    buf = io.BytesIO(); Image.new('RGB', (1376, 768), (80, 50, 30)).save(buf, 'PNG')
    img = {'candidates': [{'content': {'parts': [{'inlineData': {'data': base64.b64encode(buf.getvalue()).decode()}}]}}]}
    return {'name': 'batches/1', 'metadata': {'state': 'BATCH_STATE_SUCCEEDED'}, 'response': {'inlinedResponses': {
        'inlinedResponses': [{'metadata': {'key': f'b{o:02d}'}, 'response': img} for o in ordens]}}}


def _lote_pago(con):
    con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, cost_cents, result_ref, created_at, "
                "updated_at) VALUES ('EP-0099:imagens:lote', 'g', 'ok', 1, 1, 'batches/1', 't', 't')")
    con.commit()


def test_lote_pago_e_perdido_e_buscado_de_novo_sem_comprar(con, tmp_path):
    """EP-0038, 26/12/2026: o saldo acabou na conferência e as 29 imagens pagas sumiram com a máquina."""
    _lote_pago(con)
    con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, created_at, updated_at) "
                "VALUES ('EP-0099:visao:b03:r0', 'g', 'ok', 1, 't', 't')")      # conferida e apagada: não volta
    con.commit()
    blocos = [{'ordem': n} for n in (1, 2, 3)]
    r = midia.gerar_imagens_lote(con, 'EP-0099', blocos, 'x', tmp_path / 'imagens', get=lambda n: _job(1, 2, 3, 4),
                                 post=lambda *a, **k: pytest.fail('comprou de novo'))
    assert sorted(r['imagens']) == [1, 2] and not r['falhas']
    assert not (tmp_path / 'imagens' / 'b03.png').exists()


def test_lote_expirado_no_fornecedor_nao_derruba(con, tmp_path):
    _lote_pago(con)

    def some(n):
        raise OSError('404')
    r = midia.gerar_imagens_lote(con, 'EP-0099', [{'ordem': 1}], 'x', tmp_path / 'imagens', get=some)
    assert r['imagens'] == {} and 'buscado de novo' in r['falhas'][0]['motivo']


def test_saldo_esgotado_na_conferencia_guarda_o_lote_antes_de_parar(con, tmp_path, monkeypatch):
    from tronqueira import producao
    from tronqueira.guarda import GuardaLocal
    pasta, blocos = tmp_path / 'ep', [{'ordem': 1}, {'ordem': 2}]
    (pasta / 'imagens').mkdir(parents=True)

    def entrega(*a, **k):
        out = {}
        for n in (1, 2):
            out[n] = pasta / 'imagens' / f'b{n:02d}.png'
            out[n].write_bytes(b'png')
        return {'imagens': out, 'falhas': [], 'lote': 'batches/1'}
    monkeypatch.setattr(midia, 'gerar_imagens_lote', entrega)

    def sem_saldo(con, op_id, arq, b):
        if b['ordem'] == 2:
            raise lc.SaldoFornecedorEsgotado('HTTP 402')
        return {'ok': True}
    guarda = GuardaLocal('EP-0099', tmp_path / 'g')
    with pytest.raises(lc.SaldoFornecedorEsgotado):
        producao._imagens_em_lote(con, 'EP-0099', blocos, 'x', pasta / 'imagens', guarda, pasta, sem_saldo, {})
    nova = tmp_path / 'outra_maquina'
    assert guarda.baixar(nova) == ['lote/b01.png', 'lote/b02.png']
    monkeypatch.undo()
    _lote_pago(con)
    r = midia.gerar_imagens_lote(con, 'EP-0099', blocos, 'x', nova / 'imagens',
                                 get=lambda n: pytest.fail('já estava guardado'))
    assert sorted(r['imagens']) == [1, 2]
