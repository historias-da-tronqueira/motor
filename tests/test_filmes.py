"""Filme: vários capítulos, afirmações de mais de uma pauta, teto próprio só depois do sim do titular. Modelo simulado."""
import itertools
import json
from datetime import datetime, timezone

import pytest

from tests.test_longo_diario import CAL, FILA, _banco, ld
from tests.test_roteiro import ESCALETA, ModeloFalso, bl, con, episodio   # noqa: F401
from tronqueira import embalagem, filmes, livro_caixa, producao, roteiro
from tronqueira.portao_fontes import avaliar, carregar_claims

AGORA = datetime(2027, 1, 20, 11, 13, tzinfo=timezone.utc)
REAL = json.loads(filmes.ARQUIVO.read_text(encoding='utf-8'))


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    def grava(**troca):
        arq = tmp_path / 'filmes.json'
        arq.write_text(json.dumps({**REAL, **troca}, ensure_ascii=False), encoding='utf-8')
        monkeypatch.setattr(filmes, 'ARQUIVO', arq)
    return grava


def test_dados_dos_filmes_fecham_com_o_acervo_e_com_os_atos():
    pautas = {json.loads(l)['pauta_id'] for l in (filmes.ARQUIVO.parent / 'pautas.jsonl').read_text(encoding='utf-8').splitlines()}
    for f in REAL['filmes']:
        assert len(f['capitulos']) == roteiro.atos_de(REAL['minutos']) == 7
        assert set([f['pauta'], *f['outras']]) <= pautas and len(f['pergunta']) <= 70
    assert roteiro.atos_de(11) == 3 and abs(sum(roteiro.pesos(30)) - 1) < 1e-9


def test_sem_o_sim_do_titular_nada_sai_e_a_pauta_fica_guardada(cfg):
    cfg(autorizado_em=None)
    pautas = (('E49', 'entidades'), ('E27', 'entidades'))
    r = ld.decidir(_banco(pautas=pautas), CAL, ['E49'], AGORA, False)
    assert r['acoes'] == [{'acao': 'produzir', 'pauta': 'E27'}]


def test_autorizado_sai_um_por_semana_e_espera_o_anterior_acabar(cfg):
    cfg(autorizado_em='2027-01-02')
    banco = _banco(pautas=(('E49', 'e'), ('E42', 'e'), ('E27', 'e')))
    banco.execute('ALTER TABLE episodes ADD COLUMN created_at TEXT')
    assert ld.decidir(banco, CAL, FILA, AGORA, False)['acoes'] == [{'acao': 'produzir', 'pauta': 'E49', 'filme': True}]
    banco.execute("INSERT INTO episodes VALUES ('EP-0040', 'VALIDADO', 'E49', '2027-01-15T10:00:00')")
    assert filmes.da_vez(banco, AGORA) is None                       # faz 5 dias
    banco.execute("UPDATE episodes SET created_at = '2027-01-13T10:00:00'")
    assert filmes.da_vez(banco, AGORA) == 'E42'
    banco.execute("UPDATE episodes SET state = 'FALHA'")
    assert filmes.da_vez(banco, AGORA) is None                       # o anterior ainda pode ser retomado


def test_teto_do_filme_so_depois_do_sim(cfg, con):
    ep = episodio(con, 'E49', 'EP-0040')
    cfg(autorizado_em=None)
    with pytest.raises(livro_caixa.TetoAtingido):
        livro_caixa.checar_teto(con, 2500, episodio=ep)
    cfg(autorizado_em='2027-01-02')
    livro_caixa.checar_teto(con, 2500, episodio=ep)
    with pytest.raises(livro_caixa.TetoAtingido):
        livro_caixa.checar_teto(con, 3600, episodio=ep)
    with pytest.raises(livro_caixa.TetoAtingido):
        livro_caixa.checar_teto(con, 2500, episodio=episodio(con, "E43", "EP-0041"))
    assert producao.minutos_do_episodio(con, ep, 11) == 30


def _filme_do_teste(con, cfg):
    """Um filme com as duas primeiras pautas que têm afirmações que podem ser ditas como fato."""
    fatos = {r[0] for r in con.execute("SELECT claim_id FROM claims WHERE status = 'supported' AND narrative_use = 'afirmar' "
                                       "AND sensitivity IS NULL AND protected_narrative = 0")}
    ids = {}
    for (p,) in con.execute("SELECT pauta_id FROM pauta_verdicts ORDER BY pauta_id").fetchall():
        bons = [c['claim_id'] for c in roteiro.montar_dossie(con, p)['afirmacoes_usaveis'] if c['claim_id'] in fatos]
        if bons:
            ids[p] = bons[0]
    a, b, fora = list(ids)[:3]
    cfg(filmes=[{**REAL['filmes'][0], 'pauta': a, 'outras': [b]}])
    return a, ids[b], ids[fora]


def test_filme_usa_afirmacao_das_outras_pautas_e_so_delas(con, cfg):
    a, da_outra, de_fora = _filme_do_teste(con, cfg)
    d = roteiro.montar_dossie(con, a)
    assert da_outra in {c['claim_id'] for c in d['afirmacoes_usaveis']} and len(d['filme']['capitulos']) == 7
    claims = carregar_claims(con)
    regras = {}
    for cid in (da_outra, de_fora):
        r = avaliar({'pauta_id': a, 'categoria': d['categoria'], 'blocos': [{'ordem': 1, 'ato': 1, **bl('conflito', 'Ele passou.', [cid])}]}, claims)
        regras[cid] = {e['regra'] for e in r['erros']}
    assert 'R2' not in regras[da_outra] and 'R2' in regras[de_fora]


def _palavra(n):
    """Palavra inventada cujas 6 primeiras letras não se repetem (a regra X14 compara raízes)."""
    return ''.join(chr(97 + n // 20 ** k % 20) for k in range(6))


def test_roteiro_do_filme_sai_em_sete_atos(con, cfg):
    a, da_outra, _ = _filme_do_teste(con, cfg)
    ep = episodio(con, a, 'EP-0040')
    n = roteiro.palavras_do_ato(30, 1)
    conta = itertools.count(1)

    def enchimento(q):
        return ' '.join(_palavra(next(conta)) for _ in range(q)) + '.'

    atos = {}
    for k in range(1, 8):
        bs = [bl('conflito', enchimento(33)) for _ in range(n // 33)]
        if k == 1:
            bs = [bl('gancho', enchimento(20)), bl('ritual', f'{roteiro.ABERTURA_FIXA} {enchimento(20)}')] + bs
        if k == 7:
            bs.append(bl('fechamento', f'{enchimento(15)} {roteiro.FECHAMENTO_FIXO}'))
        atos[f'ato_{k}'] = [{'blocos': bs}]
    falso = ModeloFalso(escaleta=[{**ESCALETA, 'atos': [{'ato': i, 'o_que_acontece': 'x', 'termina_com': 'x'} for i in range(1, 8)]}], **atos)
    r = roteiro.gerar_roteiro(con, ep, minutos=30, chamar=falso)
    assert r['ok'], r.get('ultimos_erros')
    rot = json.loads(con.execute('SELECT body_json FROM script_versions').fetchone()[0])
    assert sorted({b['ato'] for b in rot['blocos']}) == list(range(1, 8)) and len(rot['direcao_de_arte']['tons']) == 7
    assert any('O nome que virou medo' in x for x in falso.de('ato 1')[0]['lembretes'])
    assert not any(roteiro.FECHAMENTO_FIXO in x for x in falso.de('ato 3')[0]['lembretes'])


def test_titulo_em_pergunta_so_no_filme():
    emb = {'titulo': 'Quem é Exu, e por que dizem que ele é o diabo?'}
    assert any('Quem é' in e for e in embalagem.checar(emb)) and not any('Quem é' in e for e in embalagem.checar({**emb, 'filme': True}))
