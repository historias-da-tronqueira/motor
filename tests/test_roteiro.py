"""Gerador de roteiro com um modelo simulado (nenhuma chamada paga)."""
import json
from pathlib import Path

import pytest

from tronqueira.db import conectar
from tronqueira.acervo import importar_lote, importar_pautas
from tronqueira.estados import mudar_estado
from tronqueira import modelos
from tronqueira.roteiro import gerar_roteiro, montar_dossie, ABERTURA_FIXA, FECHAMENTO_FIXO
from tronqueira import roteiro

RAIZ = Path(__file__).resolve().parents[1]
LOTES = RAIZ / 'fila_p' / 'lotes_aceitos'
USO = {'promptTokenCount': 6000, 'candidatesTokenCount': 900, 'totalTokenCount': 6900}


@pytest.fixture
def con(tmp_path):
    c = conectar(str(tmp_path / 't.db'))
    importar_pautas(c, RAIZ / 'data' / 'pautas.jsonl')
    for n in ('01', '02', '03'):
        importar_lote(c, LOTES / f'lote{n}_aceito.zip', n)
    return c


def episodio(con, pauta, ep='EP-0001'):
    con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?,'PAUTA','x','x')", (ep, pauta))
    con.commit()
    for s in ('APROVADA', 'PESQUISA'):
        mudar_estado(con, ep, s)
    return ep


def enchimento(n):
    """Narração com n palavras, só para atingir o tamanho."""
    # palavras únicas a cada chamada: blocos de enchimento iguais cairiam na regra X13 (bloco que repete outro)
    return ' '.join(f'noite{next(_CONTA)}' for _ in range(n)) + '.'


import itertools  # noqa: E402
_CONTA = itertools.count()


def bl(funcao, narracao, fontes=None, legenda=None):
    return {'funcao': funcao, 'narracao': narracao, 'som': {'ambiente': 'noite_mata', 'efeito': None}, 'fontes': fontes or [],
            'tela': {'imagem': 'rua de terra à noite, uma vela acesa', 'legenda': legenda, 'movimento': 'zoom_in'}}


# Para minutos=2: alvo de 184 palavras (92/min); atos de 46, 92 e 46. Os testes fixam 92/min para que os
# roteiros falsos continuem válidos quando a velocidade medida da voz mudar.
@pytest.fixture(autouse=True)
def _velocidade_fixa(monkeypatch):
    import tronqueira.roteiro as r
    monkeypatch.setattr(r, 'PALAVRAS_POR_MINUTO', 92)

FATO_E43 = 'Cacilda de Assis entrou no palco do Chacrinha, na Globo, e depois foi ao programa de Flávio Cavalcanti, na Tupi.'


def ato1(gancho=None):
    return {'blocos': [bl('gancho', gancho or enchimento(20)),
                       bl('ritual', ABERTURA_FIXA + ' ' + enchimento(18))]}


def ato2(fato=FATO_E43, fontes=('CLM-E43-002',), palavras=92):
    resto = palavras - len(fato.split())
    partes = [resto // 3, resto // 3, resto - 2 * (resto // 3)]
    return {'blocos': [bl('apresentacao', fato, list(fontes)), bl('conflito', enchimento(partes[0])),
                       bl('virada', enchimento(partes[1])), bl('climax', enchimento(partes[2]))]}


def ato3():
    return {'blocos': [bl('desfecho', enchimento(20)), bl('fechamento', enchimento(15) + ' ' + FECHAMENTO_FIXO)]}


ESCALETA = {'titulo_de_trabalho': 'teste', 'gancho_frio': 'x', 'perguntas_abertas': ['x'], 'viradas': ['x'],
            'climax': 'x', 'desfecho': 'x', 'atos': [{'ato': i, 'o_que_acontece': 'x', 'termina_com': 'x'} for i in (1, 2, 3)]}


class ModeloFalso:
    """Responde por tarefa ("escaleta", "ato 1"...): cada tarefa tem sua fila de respostas. Guarda os pedidos."""
    def __init__(self, **filas):
        self.filas = {k.replace('_', ' '): list(v) for k, v in filas.items()}
        self.pedidos = []

    def __call__(self, modelo, sistema, usuario, max_saida):
        pedido = json.loads(usuario)
        self.pedidos.append(pedido)
        fila = self.filas[pedido['tarefa']]
        r = fila.pop(0) if len(fila) > 1 else fila[0]
        if isinstance(r, Exception):
            raise r
        return json.loads(json.dumps(r)), USO

    def de(self, tarefa):
        return [p for p in self.pedidos if p['tarefa'] == tarefa]


def bom(**troca):
    base = {'escaleta': [ESCALETA], 'ato_1': [ato1()], 'ato_2': [ato2()], 'ato_3': [ato3()]}
    base.update(troca)
    return ModeloFalso(**base)


def estado(con, ep):
    return con.execute('SELECT state FROM episodes WHERE episode_id=?', (ep,)).fetchone()[0]


def ops(con):
    return [o['op_id'] for o in con.execute('SELECT op_id FROM operations ORDER BY rowid')]


def test_dossie_separa_usaveis_e_proibidas(con):
    d = montar_dossie(con, 'E43')
    ids = {a['claim_id'] for a in d['afirmacoes_usaveis']}
    assert 'CLM-E43-002' in ids and 'CLM-E43-010' not in ids
    assert any('suspensos' in x for x in d['nao_afirmar'])
    # a nota sobre o nome usado no estudo não é material de narração
    assert 'CLM-E43-015' not in ids and any('Rei da Lira' in n for n in d['notas_para_quem_escreve'])
    assert not any('estudo' in a['proposicao'].lower() for a in d['afirmacoes_usaveis'])


def test_escaleta_e_tres_atos_aprovam_e_geram_fontes_da_descricao(con):
    ep = episodio(con, 'E43')
    modelo = bom()
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'] and r['script_id'] == 'EP-0001-R1', r
    assert estado(con, ep) == 'ROTEIRO'
    assert ops(con) == ['EP-0001:roteiro:v1:escaleta', 'EP-0001:roteiro:v1:ato1',
                        'EP-0001:roteiro:v1:ato2', 'EP-0001:roteiro:v1:ato3']
    corpo = json.loads(con.execute("SELECT body_json FROM script_versions WHERE script_id='EP-0001-R1'").fetchone()[0])
    assert [b['ordem'] for b in corpo['blocos']] == list(range(1, 9)) and corpo['blocos'][-1]['ato'] == 3
    assert corpo['descricao_fontes'].startswith('Fontes desta história:')
    # cada ato recebe a escaleta; o ato 2 recebe o fim do ato 1 para emendar
    assert modelo.de('ato 2')[0]['escaleta']['titulo_de_trabalho'] == 'teste'
    assert modelo.de('ato 2')[0]['fim_do_ato_anterior'][-1]['funcao'] == 'ritual'


def test_so_o_ato_com_erro_e_reescrito(con):
    ep = episodio(con, 'E43')
    sem_fonte = ato2(fato='Em 1971, o governo tirou os programas do ar no dia seguinte, sem aviso nenhum a ninguém da casa.', fontes=())
    modelo = bom(ato_2=[sem_fonte, ato2()])
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'], r
    assert ops(con)[-1] == 'EP-0001:roteiro:v1:ato2:r1' and len(ops(con)) == 5
    refeito = modelo.de('ato 2')[1]
    assert refeito['erros_a_corrigir'][0]['regra'] == 'R1' and refeito['versao_anterior_do_ato']
    assert [h['regras'] for h in r['historico']] == [['R1'], []]


def test_erro_que_persiste_leva_a_falha(con):
    ep = episodio(con, 'E43')
    ruim = ato2(fato='Os programas foram suspensos por ato do governo, na mesma semana, sem aviso nenhum a ninguém.', fontes=('CLM-E43-010',))
    r = gerar_roteiro(con, ep, minutos=2, chamar=bom(ato_2=[ruim]))
    assert not r['ok'] and r['estado'] == 'FALHA' and len(r['historico']) == 4
    assert r['ultimos_erros'][0]['regra'] == 'R3'


def test_escaleta_cortada_tem_custo_e_leva_a_falha(con):
    ep = episodio(con, 'E43')
    r = gerar_roteiro(con, ep, minutos=2, chamar=bom(escaleta=[modelos.RespostaInvalida('cortada', USO)]))
    assert r['estado'] == 'FALHA'
    o = con.execute("SELECT result_ref, cost_cents FROM operations WHERE op_id='EP-0001:roteiro:v1:escaleta'").fetchone()
    assert o['result_ref'] == 'resposta_invalida' and o['cost_cents'] >= 1


def test_pauta_sem_pesquisa_fica_bloqueada(con):
    sem = con.execute("""SELECT pauta_id FROM topics WHERE category NOT IN ('Ficção original')
                         AND pauta_id NOT IN (SELECT pauta_id FROM pauta_verdicts) LIMIT 1""").fetchone()[0]
    ep = episodio(con, sem)
    r = gerar_roteiro(con, ep, minutos=2, chamar=ModeloFalso())
    assert r['estado'] == 'BLOQUEADO'
    assert con.execute('SELECT COUNT(*) FROM operations').fetchone()[0] == 0   # nada foi gasto


def test_ficcao_original_dispensa_dossie_e_proibe_atribuir_aos_terreiros(con):
    ep = episodio(con, 'F01')
    atribuida = ato1(gancho='Contam os mais velhos que o caminhoneiro buzinava ali, toda noite, sem saber para quem.')
    neutro = 'Toda vez que passava pela curva, ele buzinava duas vezes. Nunca soube dizer para quem.'
    modelo = bom(ato_1=[atribuida, ato1()], ato_2=[ato2(fato=neutro, fontes=())])
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'], r
    assert modelo.de('ato 1')[1]['erros_a_corrigir'][0]['regra'] == 'R8'
    assert any('ficção' in l for l in modelo.de('ato 1')[0]['lembretes'])
    assert json.loads(con.execute("SELECT body_json FROM script_versions").fetchone()[0])['descricao_fontes'] == ''


def test_ato_curto_e_reescrito_pelo_tamanho(con):
    ep = episodio(con, 'E43')
    modelo = bom(ato_2=[ato2(palavras=40), ato2()])
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'], r
    assert len(modelo.de('ato 1')) == 1 and len(modelo.de('ato 3')) == 1   # os atos certos não são refeitos
    assert modelo.de('ato 2')[1]['erros_a_corrigir'][0]['regra'] == 'E3'


def test_gancho_e_ritual_sao_conferidos(con):
    ep = episodio(con, 'E43')
    sem_ritual = {'blocos': [bl('apresentacao', enchimento(20)), bl('conflito', enchimento(26))]}
    modelo = bom(ato_1=[sem_ritual, ato1()])
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'], r
    assert [e['regra'] for e in modelo.de('ato 1')[1]['erros_a_corrigir']] == ['E1', 'E1']


def test_bloco_longo_demais_e_erro(con):
    from tronqueira.roteiro import checar_estrutura, _renumerar
    blocos = _renumerar([ato1()['blocos'], [bl('conflito', enchimento(57))] + ato2(palavras=60)['blocos'], ato3()['blocos']])
    assert 'E4' in [e['regra'] for e in checar_estrutura(blocos, 2)]


def test_raciocinio_por_familia_de_modelo():
    assert modelos.raciocinio('gemini-2.5-flash-lite') == {'thinkingBudget': 0}
    assert modelos.raciocinio('gemini-3.5-flash-lite') == {'thinkingLevel': 'minimal'}


def test_503_e_repetido_com_espera_e_429_persistente_nao_e_cobrado(monkeypatch):
    import urllib.error, urllib.request
    erros = [urllib.error.HTTPError('u', 503, 'x', {}, None)]

    class OK:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"ok": 1}'

    def falso(req, **kw):
        if erros:
            raise erros.pop(0)
        return OK()
    monkeypatch.setattr(urllib.request, 'urlopen', falso)
    esperas = []
    assert modelos._post('https://x', {}, {}, dormir=esperas.append) == {'ok': 1} and len(esperas) == 1

    def sempre_429(req, **kw):
        raise urllib.error.HTTPError('u', 429, 'x', {}, None)
    monkeypatch.setattr(urllib.request, 'urlopen', sempre_429)
    from tronqueira.livro_caixa import ErroNaoCobrado
    with pytest.raises(ErroNaoCobrado):
        modelos._post('https://x', {}, {}, dormir=lambda s: None)


def test_raciocinio_do_claude_por_modelo(monkeypatch):
    enviados = []
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'k')
    monkeypatch.setattr(modelos, '_post', lambda url, corpo, cab, **kw: enviados.append(corpo) or
                        {'content': [{'type': 'text', 'text': '{"cenas": []}'}], 'usage': {'input_tokens': 1, 'output_tokens': 1}})
    modelos.chamar('claude-haiku-5-5', 's', 'u', 100)
    modelos.chamar('claude-sonnet-5-5', 's', 'u', 100)
    assert enviados[0]['thinking'] == {'type': 'disabled'} and enviados[1]['thinking'] == {'type': 'between_tools'}


def test_pedidos_explicitam_tamanho_por_ato(con):
    from tronqueira.roteiro import pedido_escaleta, pedido_ato, palavras_do_ato
    d = montar_dossie(con, 'E43')
    _, u = pedido_escaleta(d, 'Mistério investigado', 'Fato surpreendente', 8)
    t = json.loads(u)['tamanho']
    assert t['palavras'] == 736 and [a['palavras'] for a in t['atos']] == [184, 368, 184]
    assert palavras_do_ato(8, 2) == 368
    _, u1 = pedido_ato(d, ESCALETA, 1, 8)
    _, u3 = pedido_ato(d, ESCALETA, 3, 8)
    assert any(ABERTURA_FIXA in l for l in json.loads(u1)['lembretes'])
    assert any(FECHAMENTO_FIXO in l for l in json.loads(u3)['lembretes'])


def test_bloco_que_a_automacao_nao_executa_volta_para_reescrita(con):
    ep = episodio(con, 'E43')
    ruim = ato3()
    ruim['blocos'][0]['tela']['imagem'] = 'Página de jornal com a manchete do dia sobre a mesa de madeira, em tons de sépia.'
    ruim['blocos'][0]['som'] = 'motor rugindo, rádio baixo e a voz rouca do velho'
    modelo = bom(ato_3=[ruim, ato3()])
    r = gerar_roteiro(con, ep, minutos=2, chamar=modelo)
    assert r['ok'], r
    regras = {e['regra'] for e in modelo.de('ato 3')[1]['erros_a_corrigir']}
    assert {'X5', 'X6', 'X8'} <= regras
    assert 'noite_mata' in modelo.de('ato 1')[0]['sons_disponiveis']['ambiente']


def test_pessoa_real_nao_e_nomeada_na_imagem(con):
    from tronqueira.execucao import avaliar_execucao, pessoas_reais
    pessoas = pessoas_reais(con, 'E43')
    assert 'Cacilda de Assis' in pessoas and not any('Exu' in p for p in pessoas)
    b = bl('apresentacao', enchimento(30))
    b['ordem'] = 1
    b['tela']['imagem'] = 'Cacilda de Assis no palco do auditório, de capa e cartola, sob os refletores.'
    assert [e['regra'] for e in avaliar_execucao([b], pessoas)] == ['X4']
    b['tela']['imagem'] = 'Uma mulher de costas no palco do auditório, de capa e cartola, sob os refletores.'
    assert avaliar_execucao([b], pessoas) == []


def test_imagem_nunca_mostra_o_meio(con):
    from tronqueira.execucao import avaliar_execucao
    b = bl('climax', enchimento(30))
    b['ordem'] = 1
    b['tela']['imagem'] = 'Uma árvore velha ao amanhecer com uma corda pendendo de um galho grosso.'
    assert 'X10' in [e['regra'] for e in avaliar_execucao([b])]


def test_x11_protagonista_menor_sem_sensualidade():
    from tronqueira.execucao import avaliar_execucao
    b = bl('apresentacao', 'Ela tinha doze anos quando o moço da vila pediu um beijo na encruzilhada, perto da porteira.')
    b['ordem'] = 2
    regras = [e['regra'] for e in avaliar_execucao([bl('gancho', enchimento(20)), b], protege_menor=True)]
    assert 'X11' in regras
    assert 'X11' not in [e['regra'] for e in avaliar_execucao([bl('gancho', enchimento(20)), b])]


def test_e33_e_f05_ligam_a_protecao_de_menor(con):
    from tronqueira.execucao import protege_menor
    assert protege_menor(con, 'E33') and protege_menor(con, 'F05')
    assert not protege_menor(con, 'E43')


# ---------------- revisão narrativa (etapa 04) ----------------

NOTAS = {'gancho': 4, 'clareza': 4, 'conflito': 4, 'ritmo': 4, 'desfecho': 4, 'voz': 4}


class RevisorFalso:
    def __init__(self, *pareceres):
        self.pareceres, self.pedidos = list(pareceres), []

    def __call__(self, modelo, sistema, usuario, max_saida):
        assert modelo == 'gemini-3.5-flash-lite'          # outra família, não o roteirista
        self.pedidos.append(json.loads(usuario))
        return self.pareceres.pop(0), USO


def test_revisao_aprova_e_grava_as_notas(con):
    from tronqueira.revisao import revisar
    ep = episodio(con, 'E43')
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom())['ok']
    rev = RevisorFalso({'notas': NOTAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'})
    r = revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=rev)
    assert r['ok'] and estado(con, ep) == 'REVISADO'
    gate = json.loads(con.execute('SELECT gate_result FROM script_versions WHERE episode_id=?', (ep,)).fetchone()[0])
    assert gate['revisao']['media'] == 4.0 and gate['revisao']['aprovado']


def test_revisao_reprova_reescreve_o_ato_e_aprova(con):
    from tronqueira.revisao import revisar
    ep = episodio(con, 'E43')
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom())['ok']
    ruim = {'notas': {**NOTAS, 'conflito': 2}, 'fatos': [], 'repete_trama_de': None, 'resumo': 'x',
            'problemas': [{'bloco': 4, 'criterio': 'conflito', 'o_que': 'não há obstáculo', 'como_corrigir': 'crie um rival'}]}
    rev = RevisorFalso(ruim, {'notas': NOTAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'})
    modelo = bom()
    r = revisar(con, ep, minutos=2, chamar=modelo, chamar_revisor=rev)
    assert r['ok'] and r['versao'] == 2
    pedido_reescrita = modelo.de('ato 2')[-1]
    assert any(e['regra'] == 'N-conflito' for e in pedido_reescrita['erros_a_corrigir'])
    assert [h['aprovado'] for h in r['historico']] == [False, True]


def test_revisao_trava_a_pauta_depois_de_duas_reescritas(con):
    from tronqueira.revisao import revisar
    ep = episodio(con, 'E43')
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom())['ok']
    ruim = {'notas': {**NOTAS, 'gancho': 1}, 'fatos': [], 'repete_trama_de': None, 'resumo': 'x',
            'problemas': [{'bloco': 1, 'criterio': 'gancho', 'o_que': 'fraco', 'como_corrigir': 'comece no clímax'}]}
    r = revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=RevisorFalso(ruim, ruim, ruim))
    assert not r['ok'] and estado(con, ep) == 'BLOQUEADO' and len(r['historico']) == 3


MITO = 'A moça deixou a porteira aberta naquela noite e a vela ficou acesa até o galo cantar.'


def _contestada(con, cid='CLM-E43-002'):
    con.execute("UPDATE claims SET status = 'disputed', sensitivity = NULL WHERE claim_id = ?", (cid,))
    con.commit()


def test_revisor_sabe_que_a_frase_de_versao_e_obrigatoria(con):
    """EP-0038, 26/12/2026: o portão exige a frase e o revisor descontava ritmo por ela."""
    from tronqueira.revisao import SISTEMA, revisar
    ep = episodio(con, 'E43')
    _contestada(con)
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom(ato_2=[ato2('Há quem conte assim: ' + MITO)]))['ok']
    rev = RevisorFalso({'notas': NOTAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'})
    assert revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=rev)['ok']
    marcados = [b['bloco'] for b in rev.pedidos[0]['roteiro']['blocos'] if b.get('contar_como_versao')]
    assert marcados == [3] and 'contar_como_versao' in SISTEMA


def test_reescrita_que_perde_a_frase_de_versao_e_consertada_sem_pagar_outra(con):
    from tronqueira.revisao import revisar
    ep = episodio(con, 'E43')
    _contestada(con)
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom(ato_2=[ato2('Há quem conte assim: ' + MITO)]))['ok']
    ruim = {'notas': {**NOTAS, 'ritmo': 2}, 'fatos': [], 'repete_trama_de': None, 'resumo': 'x',
            'problemas': [{'bloco': 4, 'criterio': 'ritmo', 'o_que': 'esfria', 'como_corrigir': 'corte'}]}
    rev = RevisorFalso(ruim, {'notas': NOTAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'})
    modelo = bom(ato_2=[ato2(MITO)])                   # a reescrita volta sem a frase de versão
    r = revisar(con, ep, minutos=2, chamar=modelo, chamar_revisor=rev)
    assert r['ok'] and r['versao'] == 2 and estado(con, ep) == 'REVISADO'
    assert len(modelo.de('ato 2')) == 1                # nenhuma correção de portão paga
    corpo = json.loads(con.execute('SELECT body_json FROM script_versions WHERE episode_id=? AND version=2', (ep,)).fetchone()[0])
    assert corpo['blocos'][2]['narracao'].startswith('Há quem conte assim: ')


def test_semelhanca_de_texto_ignora_abertura_e_fechamento():
    from tronqueira.revisao import semelhanca
    a = [{'narracao': ABERTURA_FIXA + ' o rei chamou o raio e o raio queimou a casa ' + FECHAMENTO_FIXO}]
    b = [{'narracao': ABERTURA_FIXA + ' a moça cruzou o rio na noite sem lua e não voltou ' + FECHAMENTO_FIXO}]
    assert semelhanca(a, b) == 0.0 and semelhanca(a, a) == 1.0


def test_x12_continua_so_a_partir_do_bloco_3_e_nunca_duas_vezes():
    from tronqueira.execucao import avaliar_execucao
    b1, b2 = bl('gancho', enchimento(20)), bl('ritual', ABERTURA_FIXA + ' ' + enchimento(18))
    b3, b4, b5 = (bl('apresentacao', enchimento(25)) for _ in range(3))
    for i, b in enumerate((b1, b2, b3, b4, b5), 1):
        b['ordem'] = i
    b4['tela'] = {'continua': True, 'movimento': 'zoom_out'}
    assert [e for e in avaliar_execucao([b1, b2, b3, b4, b5]) if e['regra'] in ('X12', 'X9')] == []
    b5['tela'] = {'continua': True, 'movimento': 'zoom_in'}
    b2['tela'] = {'continua': True, 'movimento': 'zoom_in'}
    regras = [(e['bloco'], e['regra']) for e in avaliar_execucao([b1, b2, b3, b4, b5])]
    assert (2, 'X12') in regras and (5, 'X12') in regras


def test_json_com_frase_antes_e_cerca():
    from tronqueira.modelos import _json_do_texto
    assert _json_do_texto('Aqui está o ato:\n```json\n{"blocos": [1]}\n```') == {'blocos': [1]}
    assert _json_do_texto('Segue.\n{"blocos": []}\nQualquer coisa') == {'blocos': []}
    # resposta, correção e resposta final (EP-0015, 14/12): vale o último objeto
    t = '{"cortes":[{"bloco_inicial":15}]}\n\nCorreção: passa de 90 s. Resposta final:\n\n{"cortes":[]}'
    assert _json_do_texto(t) == {'cortes': []}
    import pytest
    with pytest.raises(ValueError):
        _json_do_texto('nada aqui')


def test_x13_pega_bloco_que_repete_outro():
    from tronqueira.execucao import avaliar_execucao
    texto = 'Oxum entrou na mata com mel nos dedos e lenços na cintura, dançando devagar entre as árvores escuras'
    blocos = [{'ordem': 1, 'narracao': texto}, {'ordem': 2, 'narracao': 'Ogum ergueu os olhos da fogueira apagada.'},
              {'ordem': 3, 'narracao': texto + ' outra vez.'}]
    x13 = [e for e in avaliar_execucao(blocos) if e['regra'] == 'X13']
    assert [e['bloco'] for e in x13] == [3]


def test_trama_so_repete_quando_conflito_motivacao_e_desfecho_coincidem():
    from tronqueira.revisao import julgar
    notas = {c: 4 for c in ('gancho', 'clareza', 'conflito', 'ritmo', 'desfecho', 'voz')}
    tema = julgar({'notas': notas, 'fatos': [], 'repete_trama_de': 'EP-0001',
                   'trama_coincide': {'conflito': False, 'motivacao': True, 'desfecho': False}}, 0.0)
    assert tema['aprovado']
    igual = julgar({'notas': notas, 'fatos': [], 'repete_trama_de': 'EP-0001',
                    'trama_coincide': {'conflito': True, 'motivacao': True, 'desfecho': True}}, 0.0)
    assert not igual['aprovado']
    sem_detalhe = julgar({'notas': notas, 'fatos': [], 'repete_trama_de': 'EP-0001'}, 0.0)
    assert not sem_detalhe['aprovado']


def test_frases_fixas_nao_contam_no_limite_do_bloco():
    from tronqueira.roteiro import checar_estrutura, _renumerar
    def com_fecho(proprias):
        fim = [bl('desfecho', enchimento(20)), bl('fechamento', enchimento(proprias) + ' ' + FECHAMENTO_FIXO)]
        return _renumerar([ato1()['blocos'], ato2()['blocos'], fim])
    assert 'E4' not in [e['regra'] for e in checar_estrutura(com_fecho(38), 2)]   # 48 palavras, como o EP-0007
    assert 'E4' in [e['regra'] for e in checar_estrutura(com_fecho(57), 2)]


def test_roteiro_reprovado_por_regra_que_mudou_e_reaproveitado_sem_pagar(con, monkeypatch):
    import tronqueira.roteiro as roteiro
    from tronqueira.estados import mudar_estado
    ep = episodio(con, 'E43')
    with monkeypatch.context() as m:
        m.setattr(roteiro, 'SOBRA_BLOCO', 0)
        m.setattr(roteiro, 'MAX_PALAVRAS_BLOCO', 10)          # a regra "antiga", mais dura
        r = gerar_roteiro(con, ep, minutos=2, chamar=bom())
        assert not r['ok'] and estado(con, ep) == 'FALHA'
        mudar_estado(con, ep, 'PESQUISA', 'retomada')
        assert roteiro.reaproveitar_roteiro(con, ep, 2)['motivo'] == 'continua reprovado'
        assert estado(con, ep) == 'PESQUISA'
    pagas = len(ops(con))
    r = roteiro.reaproveitar_roteiro(con, ep, 2)                # regra corrigida: aproveita o que já foi pago
    assert r['ok'] and r['reaproveitado'] and estado(con, ep) == 'ROTEIRO'
    assert len(ops(con)) == pagas
    g = json.loads(con.execute('SELECT gate_result FROM script_versions WHERE episode_id=?', (ep,)).fetchone()[0])
    assert g['ok'] and g['reaproveitado']['regras_antes'] == ['E4']


def test_revisor_so_compara_com_outras_pautas_ja_revisadas(con):
    from tronqueira.revisao import anteriores
    def roteiro(ep, pauta, estado, gate):
        con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?,?,'x','x')",
                    (ep, pauta, estado))
        con.execute("INSERT INTO script_versions (script_id, episode_id, version, model, prompt_hash, body_json, "
                    "gate_result, created_at) VALUES (?,?,1,'m','h',?,?,?)",
                    (f'{ep}-R1', ep, json.dumps({'blocos': []}), json.dumps(gate), ep))
    roteiro('EP-0010', 'E33', 'VALIDADO', {'ok': True, 'revisao': {'aprovado': True}})    # outra pauta, publicada
    roteiro('EP-0011', 'E43', 'BLOQUEADO', {'ok': True, 'revisao': {'aprovado': False}})  # 1ª tentativa da mesma pauta
    roteiro('EP-0012', 'F05', 'BLOQUEADO', {'ok': True, 'revisao': {'aprovado': False}})  # outra pauta, nunca revisada
    roteiro('EP-0013', 'F19', 'VALIDADO', {'ok': True})                                    # antiga, antes da revisão
    con.commit()
    ep = episodio(con, 'E43', 'EP-0014')
    assert sorted(p['episode_id'] for p in anteriores(con, ep)) == ['EP-0010', 'EP-0013']


def test_revisao_nova_quando_o_pedido_muda(con):
    from tronqueira.revisao import revisar
    from tronqueira.estados import mudar_estado
    ep = episodio(con, 'E43')
    assert gerar_roteiro(con, ep, minutos=2, chamar=bom())['ok']
    ruim = {'notas': {**NOTAS, 'gancho': 1}, 'fatos': [], 'repete_trama_de': None, 'resumo': 'x',
            'problemas': [{'bloco': 1, 'criterio': 'gancho', 'o_que': 'fraco', 'como_corrigir': 'comece no clímax'}]}
    import tronqueira.revisao as revisao
    revisao_max = revisao.MAX_REESCRITAS
    revisao.MAX_REESCRITAS = 0
    try:
        assert not revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=RevisorFalso(ruim))['ok']
        mudar_estado(con, ep, 'ROTEIRO', 'desbloqueado: teste')
        # mesmo pedido: o parecer já pago é reaproveitado, o revisor não é chamado de novo
        assert not revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=RevisorFalso())['ok']
        mudar_estado(con, ep, 'ROTEIRO', 'desbloqueado: teste')
        # pedido diferente (um episódio revisado de outra pauta entrou na comparação): revisão nova, paga
        con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES ('EP-0009','E33','VALIDADO','x','x')")
        con.execute("INSERT INTO script_versions (script_id, episode_id, version, model, prompt_hash, body_json, gate_result, "
                    "created_at) VALUES ('EP-0009-R1','EP-0009',1,'m','h',?,?,'y')",
                    (json.dumps({'blocos': [], 'titulo_de_trabalho': 'outro'}), json.dumps({'ok': True, 'revisao': {'aprovado': True}})))
        con.commit()
        rev = RevisorFalso({'notas': NOTAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'})
        assert revisar(con, ep, minutos=2, chamar=bom(), chamar_revisor=rev)['ok'] and len(rev.pedidos) == 1
    finally:
        revisao.MAX_REESCRITAS = revisao_max


def test_conferencia_de_fatos_no_revisor():
    import json as _json
    from tronqueira.revisao import _erros_do_parecer, julgar, pedido
    notas = {c: 4 for c in ('gancho', 'clareza', 'conflito', 'ritmo', 'desfecho', 'voz')}
    fatos = [{'bloco': 3, 'tipo': 'contradiz', 'o_que': 'diz 1718 em Olinda; a fonte diz Recife'},
             {'bloco': 5, 'tipo': 'sem_fonte', 'o_que': 'ensinamento apresentado como doutrina'}]
    assert not julgar({'notas': notas}, 0.0)['aprovado']                       # sem conferência não aprova
    r = julgar({'notas': notas, 'fatos': fatos}, 0.0)
    assert r['motivos'] == ['bloco 3: contradiz a fonte', 'bloco 5: fato sem fonte']
    assert julgar({'notas': notas, 'fatos': fatos[1:]}, 0.0, ficcao=True)['aprovado']   # ficção: sem_fonte não vale
    assert julgar({'notas': notas, 'fatos': [{'bloco': 1, 'tipo': 'talvez'}]}, 0.0)['aprovado']
    rot = {'categoria': 'Lenda popular', 'blocos': [{'ordem': 3, 'narracao': 'x', 'fontes': ['CLM-E25-006']},
                                                     {'ordem': 5, 'narracao': 'y'}]}
    erros = _erros_do_parecer({'fatos': fatos, 'problemas': []}, r, rot)
    assert [(e['bloco'], e['regra']) for e in erros] == [(3, 'F-contradiz'), (5, 'F-sem_fonte')]
    claims = {'CLM-E25-006': {'proposition': 'Meyer situa Antônia em Recife por volta de 1718.'}}
    blocos = _json.loads(pedido(rot, [], claims))['roteiro']['blocos']
    assert blocos[0]['afirmacoes'] == ['Meyer situa Antônia em Recife por volta de 1718.'] and blocos[1]['afirmacoes'] == []


def test_resposta_cortada_traz_o_texto_e_os_blocos_para_o_log():
    from tronqueira import modelos
    dados = {'stop_reason': 'max_tokens', 'usage': {'output_tokens': 8900},
             'content': [{'type': 'text', 'text': '{"blocos": [' + '{"narracao": "a mesma frase de novo"},' * 50}]}
    try:
        modelos.resposta_anthropic(dados)
        assert False, 'devia acusar corte'
    except modelos.RespostaInvalida as e:
        assert 'blocos: text' in str(e) and e.texto.startswith('{"blocos"')
        assert roteiro._maior_repeticao(e.texto) is not None


def test_texto_sem_laco_nao_acusa_repeticao():
    assert roteiro._maior_repeticao('uma história comprida sem laço nenhum, cada frase diferente da outra.') is None


def test_licoes_das_reprovacoes_voltam_para_o_pedido():
    """21/12: o que o revisor mais reprovou em outros episódios vai no pedido da escaleta e dos atos."""
    import json as _json
    import sqlite3 as _sql
    from tronqueira import roteiro as R
    con = _sql.connect(':memory:')
    con.execute('CREATE TABLE script_versions (script_id TEXT, episode_id TEXT, gate_result TEXT, created_at TEXT)')

    def rev(ep, ritmo, fatos=(), motivos=()):
        g = {'erros': [], 'revisao': {'notas': {'gancho': 4, 'clareza': 4, 'conflito': 4, 'ritmo': ritmo,
                                                'desfecho': 4, 'voz': 4},
                                      'motivos': list(motivos),
                                      'parecer': {'problemas': [{'criterio': 'ritmo', 'como_corrigir': f'enxugue {ep}'}],
                                                  'fatos': [{'tipo': t} for t in fatos]}}}
        con.execute('INSERT INTO script_versions VALUES (?,?,?,?)', (ep + '-R1', ep, _json.dumps(g), ep))

    rev('EP-0001', 2, fatos=['contradiz'])
    rev('EP-0002', 3, motivos=['repete a trama de EP-0001'])
    rev('EP-0003', 5)
    rev('EP-0009', 1)          # o próprio episódio não conta
    licoes = R.licoes_recentes(con, 'EP-0009')
    assert licoes[0].startswith('Fatos:') and 'em 1 das últimas 3' in licoes[0]
    assert licoes[1].startswith('Trama:')
    assert licoes[2].startswith('ritmo:') and 'em 2 das últimas 3' in licoes[2] and 'enxugue' in licoes[2]
    assert not any(l.startswith('gancho') for l in licoes)
    d = {'pauta_id': 'X', 'categoria': 'Lenda popular'}
    _, u = R.pedido_escaleta(d, 'Origem', 'Pergunta', 7, licoes)
    assert _json.loads(u)['licoes_dos_roteiros_anteriores'] == licoes
    _, u1 = R.pedido_ato(d, {}, 1, 7, licoes=licoes)
    _, u2 = R.pedido_ato(d, {}, 2, 7, licoes=licoes)
    assert 'licoes_dos_roteiros_anteriores' in u1 and u1.split('"tarefa"')[0] == u2.split('"tarefa"')[0]
    _, u0 = R.pedido_ato(d, {}, 1, 7)
    assert 'licoes_dos_roteiros_anteriores' not in u0


def test_afirmacao_contestada_ganha_a_moldura_de_versao_sem_modelo():
    from tronqueira.roteiro import contar_como_versao, VERSAO
    from tronqueira.portao_fontes import DIVERGENCIA, _norm
    blocos = [{'ordem': 1, 'funcao': 'gancho', 'narracao': 'A lâmina desceu.'},
              {'ordem': 2, 'funcao': 'conflito', 'narracao': 'A mãe cortou o próprio rosto.'}]
    erros = [{'bloco': n, 'regra': 'R3', 'msg': 'CLM-1 é contestada: conte como versão'} for n in (1, 2)]
    assert contar_como_versao(blocos, erros) == 1
    assert blocos[0]['narracao'] == 'A lâmina desceu.' and blocos[1]['narracao'].startswith(VERSAO)
    assert DIVERGENCIA.search(_norm(blocos[1]['narracao']))
    assert contar_como_versao(blocos, erros) == 0


def test_gancho_com_pequena_sobra_passa_e_com_sobra_grande_nao():
    from tronqueira.roteiro import checar_estrutura, _renumerar
    def regras(n):
        b = _renumerar([ato1()['blocos'], ato2()['blocos'], ato3()['blocos']])
        b[0] = {**b[0], 'narracao': enchimento(n)}
        return [e['regra'] for e in checar_estrutura(b, 2) if e['bloco'] == 1]
    assert 'E1' not in regras(31) and 'E1' in regras(37)
