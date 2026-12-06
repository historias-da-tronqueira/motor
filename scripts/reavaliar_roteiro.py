"""Reavalia, sem chamar modelo, a última versão do roteiro de um episódio em FALHA depois de uma correção no
portão (ex.: 15/11/2026, fontes escritas como texto). Se passar, grava o novo resultado e põe o episódio em
ROTEIRO; a produção segue dali sem pagar outro roteiro."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira.estados import mudar_estado  # noqa: E402
from tronqueira.execucao import avaliar_execucao, pessoas_reais, protege_menor  # noqa: E402
from tronqueira.portao_fontes import autores_da_pauta, avaliar, carregar_claims, descricao_fontes  # noqa: E402
from tronqueira.roteiro import checar_estrutura, palavras  # noqa: E402


def reavaliar(con, ep, minutos=8):
    e = con.execute('SELECT * FROM episodes WHERE episode_id = ?', (ep,)).fetchone()
    v = con.execute('SELECT * FROM script_versions WHERE episode_id = ? ORDER BY version DESC LIMIT 1', (ep,)).fetchone()
    rot = json.loads(v['body_json'])
    portao = avaliar(rot, carregar_claims(con), autores_da_pauta(con, e['pauta_id']))
    erros = (checar_estrutura(rot['blocos'], minutos) + portao['erros'] +
             avaliar_execucao(rot['blocos'], pessoas_reais(con, e['pauta_id']), protege_menor=protege_menor(con, e['pauta_id'])))
    if erros:
        return {'ok': False, 'erros': erros}
    rot['descricao_fontes'] = descricao_fontes(con, portao['claims_usadas'])
    antigo = json.loads(v['gate_result'])
    novo = {**antigo, 'ok': True, 'erros': [], 'avisos': portao['avisos'], 'claims_usadas': portao['claims_usadas'],
            'reavaliado': 'fontes resolvidas para id no portão corrigido', 'palavras': palavras(rot['blocos'])}
    con.execute('UPDATE script_versions SET body_json = ?, gate_result = ? WHERE script_id = ?',
                (json.dumps(rot, ensure_ascii=False), json.dumps(novo, ensure_ascii=False), v['script_id']))
    con.commit()
    if e['state'] == 'FALHA':
        mudar_estado(con, ep, 'PESQUISA', 'retomada para reavaliar o roteiro')
    mudar_estado(con, ep, 'ROTEIRO', f"{v['script_id']} aprovado na reavaliação do portão de fontes")
    return {'ok': True, 'script_id': v['script_id'], 'palavras': novo['palavras']}


if __name__ == '__main__':
    con = sqlite3.connect(sys.argv[1])
    con.row_factory = sqlite3.Row
    print(json.dumps(reavaliar(con, sys.argv[2]), ensure_ascii=False, indent=1)[:3000])
