"""Crédito esgotado para sem repetir; resultado incerto de imagem não vira nova cobrança.
Adaptado do PR #68 (auditoria de 04/12): 5xx continua sendo repetido, como hoje."""
import io
import urllib.error
import urllib.request
from unittest.mock import Mock

import pytest

from tronqueira import livro_caixa as lc, midia, modelos
from tronqueira.db import conectar

GEMINI = 'https://generativelanguage.googleapis.com/v1beta/models/x:generateContent'
DEPLETED = '{"error":{"message":"Your prepayment credits are depleted. Please go to AI Studio."}}'


def _falhar(monkeypatch, code, body):
    monkeypatch.setenv('GEMINI_API_KEY', 'SINTETICO')
    fake = Mock(side_effect=lambda *a, **k: (_ for _ in ()).throw(
        urllib.error.HTTPError(GEMINI, code, 'fixture', {}, io.BytesIO(body.encode()))))
    monkeypatch.setattr(urllib.request, 'urlopen', fake)
    return fake


@pytest.mark.parametrize('cliente', ['midia', 'modelos'])
@pytest.mark.parametrize('code', [402, 429])
def test_credito_esgotado_para_sem_repetir_e_sem_cobranca(monkeypatch, cliente, code):
    fake = _falhar(monkeypatch, code, DEPLETED)
    dormir = Mock()
    con = conectar(':memory:')
    with pytest.raises(lc.SaldoFornecedorEsgotado):
        with lc.operacao(con, 'EP-9999:x', 'gemini-3.1-flash-lite-image', 20):
            if cliente == 'midia':
                midia._post('models/x:generateContent', {}, dormir=dormir, tentativas=3)
            else:
                modelos._post(GEMINI, {}, {}, dormir=dormir)
    assert fake.call_count == 1 and not dormir.called
    assert con.execute("SELECT status FROM operations").fetchone()[0] == 'failed_not_billed'


def test_429_comum_continua_como_antes(monkeypatch):
    fake = _falhar(monkeypatch, 429, '{"error":{"message":"quota"}}')
    with pytest.raises(lc.ErroNaoCobrado):
        modelos._post(GEMINI, {}, {}, dormir=Mock())
    assert fake.call_count == len(modelos.ESPERAS) + 1


def test_credito_esgotado_so_com_a_mensagem():
    assert lc.credito_esgotado(402, DEPLETED) and lc.credito_esgotado(429, DEPLETED)
    assert not lc.credito_esgotado(402, '{"error":{"message":"outro"}}')
    assert not lc.credito_esgotado(500, DEPLETED)


def test_imagem_com_rede_incerta_nao_abre_tentativa_nova(tmp_path):
    con = conectar(':memory:')
    chamada = Mock(side_effect=TimeoutError('fixture'))
    with pytest.raises(lc.OperacaoIncerta):
        midia.gerar_imagens_avulsas(con, 'EP-9999', [{'ordem': 1, 'narracao': 'teste', 'tela': {'imagem': 'teste'}}],
                                    'Umbanda', tmp_path, post=chamada)
    assert chamada.call_count == 1
    assert tuple(con.execute('SELECT COUNT(*), MAX(status) FROM operations').fetchone()) == (1, 'unknown')


def test_recusa_conhecida_ainda_tenta_de_novo(tmp_path):
    con = conectar(':memory:')
    chamada = Mock(side_effect=lc.ErroNaoCobrado('HTTP 400'))
    r = midia.gerar_imagens_avulsas(con, 'EP-9999', [{'ordem': 1, 'narracao': 'teste', 'tela': {'imagem': 'teste'}}],
                                    'Umbanda', tmp_path, post=chamada)
    assert chamada.call_count == 3 and len(r['falhas']) == 3


def test_visao_pede_parecer_de_novo_antes_de_aprovar_sem_parecer(tmp_path):
    from tronqueira import modelos, visao
    img = tmp_path / 'b01.png'
    img.write_bytes(b'png')
    con = conectar(':memory:')
    chamadas = []

    def chamar(*a, **k):
        chamadas.append(1)
        if len(chamadas) == 1:
            raise modelos.RespostaInvalida('lixo', {'input_tokens': 10, 'output_tokens': 5})
        return {'texto_ou_marca': 'sim', 'fiel_a_cena': 4}, {'input_tokens': 10, 'output_tokens': 5}
    j = visao.conferir(con, 'EP-9999:visao:b01:r1', img, {'tela': {'imagem': 'x'}, 'narracao': 'y'}, chamar=chamar)
    assert len(chamadas) == 2 and j['ok'] is False and 'texto_ou_marca' in j['motivos']


def test_visao_nota_fora_da_escala_reprova():
    from tronqueira import visao
    assert visao.julgar({'fiel_a_cena': 9})['ok'] is False
    assert visao.julgar({'fiel_a_cena': 4})['ok'] is True


def test_revisao_nota_invalida_reprova_sem_quebrar():
    from tronqueira import revisao
    notas = {c: 5 for c in revisao.CRITERIOS}
    notas[list(revisao.CRITERIOS)[0]] = 'excelente'
    r = revisao.julgar({'notas': notas}, 0.0)
    assert r['aprovado'] is False and 'sem nota válida' in r['motivos'][0]
    notas[list(revisao.CRITERIOS)[0]] = 7
    assert revisao.julgar({'notas': notas}, 0.0)['aprovado'] is False
