import json
import sqlite3

from scripts.texto_para_site import exportar, paragrafos


def _bloco(ordem, ato, cenario, narr):
    return {'ordem': ordem, 'ato': ato, 'narracao': narr, 'tela': {'cenario': cenario}, 'fontes': ['CLM-X-1']}


def test_blocos_do_mesmo_cenario_viram_um_paragrafo():
    rot = {'blocos': [_bloco(1, 1, 'rua', 'A noite caiu.'), _bloco(2, 1, 'rua', 'Ninguém saiu.'),
                      _bloco(3, 1, 'casa', 'Dentro, a vela.'), _bloco(4, 2, 'casa', 'Outro ato.')]}
    assert paragrafos(rot) == ['A noite caiu. Ninguém saiu.', 'Dentro, a vela.', 'Outro ato.']


def test_exporta_so_a_ultima_versao_aprovada_e_so_a_narracao(tmp_path):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE script_versions (episode_id, version, body_json, gate_result)')
    aprovado = {'titulo_de_trabalho': 'T', 'blocos': [_bloco(1, 1, 'rua', 'Texto aprovado.')]}
    reprovado = {'blocos': [_bloco(1, 1, 'rua', 'Texto reprovado.')]}
    con.execute('INSERT INTO script_versions VALUES (?,?,?,?)', ('EP-1', 1, json.dumps(aprovado), '{"ok": true}'))
    con.execute('INSERT INTO script_versions VALUES (?,?,?,?)', ('EP-1', 2, json.dumps(reprovado), '{"ok": false}'))
    arq = exportar(con, 'EP-1', [{'episodio': 'EP-1', 'youtube_video_id': 'abcdefghijk', 'titulo': 'Título'}], tmp_path)
    d = json.loads(arq.read_text(encoding='utf-8'))
    assert d == {'episodio': 'EP-1', 'youtube': 'abcdefghijk', 'titulo': 'Título', 'paragrafos': ['Texto aprovado.']}
    assert 'CLM' not in arq.read_text(encoding='utf-8')


def test_sem_video_no_ar_nao_exporta(tmp_path):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE script_versions (episode_id, version, body_json, gate_result)')
    assert exportar(con, 'EP-1', [{'episodio': 'EP-1'}], tmp_path) is None


def test_paragrafo_longo_quebra_e_palavra_repetida_some():
    longo = ' '.join(['palavra'] * 40)
    rot = {'blocos': [_bloco(i, 1, None, longo) for i in range(1, 5)] + [_bloco(5, 1, None, 'Lá lá fora, chovia.')]}
    ps = paragrafos(rot)
    assert len(ps) >= 2 and ps[-1].endswith('Lá fora, chovia.')
