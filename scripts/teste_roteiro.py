"""Teste de roteiro real: gera roteiros de algumas pautas com vários modelos e compara.

Uso (no GitHub Actions, com as chaves nos segredos):
    python scripts/teste_roteiro.py --pautas E43,I05,F01 \
        --modelos gemini-3.5-flash-lite,claude-haiku-5-5,claude-sonnet-5-5 --minutos 8 --saida resultados

Para cada pauta e modelo: um episódio novo num banco temporário, o gerador completo v2
(dossiê → escaleta → 3 atos → estrutura e portão de fontes → reescrita só dos atos com erro)
e o custo real do livro-caixa. Saída:
- resumo.json: aprovado?, rodadas, regras violadas por rodada, palavras, blocos, custo;
- roteiros/<pauta>_<modelo>.json: o roteiro (escaleta + blocos + fontes da descrição);
- LEITURA.md: cada roteiro como tabela audiovisual (tela | narração | som), para ler e comparar.
"""
import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from tronqueira.db import conectar                      # noqa: E402
from tronqueira.acervo import importar_lote, importar_pautas   # noqa: E402
from tronqueira.estados import mudar_estado             # noqa: E402
from tronqueira.roteiro import gerar_roteiro            # noqa: E402

TETO_TESTE_CENTAVOS = 1500     # R$ 15 no teste inteiro; a estimativa real é bem menor


def preparar_banco(caminho):
    con = conectar(str(caminho))
    importar_pautas(con, RAIZ / 'data' / 'pautas.jsonl')
    for z in sorted((RAIZ / 'fila_p' / 'lotes_aceitos').glob('lote*_aceito.zip')):
        importar_lote(con, z, z.name[4:6])
    return con


def _celula(x):
    return str(x or '').replace('|', '/').replace('\n', ' ').strip()


def _som(som):
    if isinstance(som, dict):
        return _celula(' + '.join(x for x in (som.get('ambiente'), som.get('efeito')) if x))
    return _celula(som)


def tabela_audiovisual(rot):
    esc = rot.get('escaleta') or {}
    partes = [f"**Título de trabalho:** {_celula(rot.get('titulo_de_trabalho'))}",
              f"**Gancho planejado:** {_celula(esc.get('gancho_frio'))}",
              f"**Perguntas que prendem:** {_celula('; '.join(esc.get('perguntas_abertas') or []))}",
              f"**Clímax:** {_celula(esc.get('climax'))}", '',
              '| # | Ato · função | Tela (imagem · legenda · movimento) | Narração | Som |',
              '|---|---|---|---|---|']
    for b in rot.get('blocos', []):
        t = b.get('tela') or {}
        tela = _celula(t.get('imagem')) + (f" · *legenda:* {_celula(t.get('legenda'))}" if t.get('legenda') else '') \
            + f" · *{_celula(t.get('movimento'))}*"
        fontes = f" `[{', '.join(b.get('fontes'))}]`" if b.get('fontes') else ''
        partes.append(f"| {b.get('ordem')} | {b.get('ato', '')} · {_celula(b.get('funcao'))} | {tela} | "
                      f"{_celula(b.get('narracao'))}{fontes} | {_som(b.get('som'))} |")
    if rot.get('aviso_descricao'):
        partes += ['', f"**Aviso na descrição:** {rot['aviso_descricao']}"]
    if rot.get('descricao_fontes'):
        partes += ['', '**Descrição do vídeo (fontes):**', '', '```', rot['descricao_fontes'], '```']
    return '\n'.join(partes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pautas', default='E43,I05,F01')
    ap.add_argument('--modelos', default='gemini-3.5-flash-lite,claude-haiku-5-5,claude-sonnet-5-5')
    ap.add_argument('--minutos', type=int, default=8)
    ap.add_argument('--saida', default='resultados')
    a = ap.parse_args()
    saida = Path(a.saida)
    (saida / 'roteiros').mkdir(parents=True, exist_ok=True)
    con = preparar_banco(saida / 'teste.db')
    resumo, leitura, n, parar = [], ['# Teste de roteiro v2: roteiros audiovisuais para leitura\n'], 0, False
    for pauta in a.pautas.split(','):
        if parar:
            break
        for modelo in a.modelos.split(','):
            n += 1
            ep = f'EP-T{n:03d}'
            con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?,'PAUTA','t','t')",
                        (ep, pauta))
            con.commit()
            mudar_estado(con, ep, 'APROVADA', 'teste de roteiro')
            mudar_estado(con, ep, 'PESQUISA', 'acervo aceito')
            try:
                r = gerar_roteiro(con, ep, modelo=modelo, minutos=a.minutos)
            except Exception as e:      # registra e segue para o próximo; o livro-caixa já marcou a operação
                r = {'ok': False, 'excecao': f'{type(e).__name__}: {str(e)[:200]}'}
            versoes = con.execute('SELECT script_id, body_json, gate_result FROM script_versions WHERE episode_id=? ORDER BY version',
                                  (ep,)).fetchall()
            custo = con.execute("SELECT COALESCE(SUM(cost_cents),0) FROM operations WHERE op_id LIKE ? AND status='ok'",
                                (f'{ep}:%',)).fetchone()[0]
            gate = json.loads(versoes[-1]['gate_result']) if versoes else {}
            linha = {'pauta': pauta, 'modelo': modelo, 'episodio': ep, 'aprovado': r.get('ok'),
                     'motivo': r.get('motivo'), 'custo_centavos_brl': custo, 'excecao': r.get('excecao'),
                     'chamadas': con.execute("SELECT COUNT(*) FROM operations WHERE op_id LIKE ?", (f'{ep}:%',)).fetchone()[0],
                     'palavras': gate.get('palavras'), 'blocos': gate.get('blocos'),
                     'rodadas': gate.get('historico', []), 'erros_finais': gate.get('erros', []),
                     'avisos': gate.get('avisos', [])}
            resumo.append(linha)
            if versoes:
                ultimo = json.loads(versoes[-1]['body_json'])
                (saida / 'roteiros' / f'{pauta}_{modelo}.json').write_text(json.dumps(ultimo, ensure_ascii=False, indent=1), encoding='utf-8')
                status = 'APROVADO' if r.get('ok') else 'REPROVADO (última versão)'
                rodadas = ' → '.join(f"{h['palavras']} palavras, {','.join(h['regras']) or 'ok'}" for h in linha['rodadas'])
                leitura.append(f"\n---\n\n## {pauta} · {modelo} · {status}\n\n*{linha['blocos']} blocos (imagens), "
                               f"{linha['palavras']} palavras, {linha['chamadas']} chamadas, custo R$ {custo / 100:.2f}. "
                               f"Rodadas: {rodadas}*\n")
                if not r.get('ok'):
                    leitura.append('Erros que sobraram: ' + '; '.join(f"[{e['regra']} bloco {e['bloco']}] {e['msg']}"
                                                                      for e in linha['erros_finais'][:8]) + '\n')
                leitura.append(tabela_audiovisual(ultimo))
            print(json.dumps({k: linha[k] for k in ('pauta', 'modelo', 'aprovado', 'palavras', 'chamadas', 'custo_centavos_brl')},
                             ensure_ascii=False), flush=True)
            total = sum(x['custo_centavos_brl'] for x in resumo)
            if total > TETO_TESTE_CENTAVOS:
                print(f'teto do teste atingido: R$ {total / 100:.2f}')
                parar = True
                break
    (saida / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding='utf-8')
    (saida / 'LEITURA.md').write_text('\n'.join(leitura), encoding='utf-8')


if __name__ == '__main__':
    main()
