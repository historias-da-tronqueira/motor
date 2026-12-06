"""Valida os zips da caixa de entrada da fila P e escreve um relatório em Markdown por lote.

Uso: python scripts/validar_entrada.py fila_p/entrada/lote07_pesquisa.zip [...] --saida relatorios/
Sai com o número do lote e o resultado no nome do arquivo: relatorios/lote07_OK.md ou lote07_ERROS.md.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira.validar_lote import validate  # noqa: E402


def relatorio(zip_path: Path) -> tuple:
    m = re.search(r'lote(\d{2})', zip_path.name)
    if not m:
        return 'sem_numero', f'# {zip_path.name}\n\nO nome do arquivo precisa ter o número do lote (ex.: `lote07_pesquisa.zip`).\n', False
    lote = m.group(1)
    try:
        r = validate(str(zip_path), lote, sample_rate=0.2, seed=int(lote))
    except Exception as e:                       # zip corrompido ou formato inesperado
        return lote, f'# Lote {lote}: o zip não pôde ser lido\n\n```\n{e}\n```\n', False
    # A validação pode parar antes de contar (arquivo obrigatório ausente no zip): contagem vazia, erros mantidos
    # (auditoria S03-11).
    c = {'fontes': 0, 'trechos': 0, 'afirmacoes': 0, 'pautas': 0, 'por_status': {}, **(r.get('counts') or {})}
    r = {'ok': False, 'errors': [], 'warnings': [], 'amostra_para_auditoria': [], **r}
    linhas = [f"# Lote {lote}: {'validação OK' if r['ok'] else 'ERROS na validação'}", '',
              f"Arquivo: `{zip_path}`", '',
              f"- Fontes: {c['fontes']} · trechos: {c['trechos']} · afirmações: {c['afirmacoes']} · pautas: {c['pautas']}",
              f"- Por status: {', '.join(f'{k} {v}' for k, v in sorted(c['por_status'].items()))}", '']
    if r['errors']:
        linhas += ['## Erros (o lote volta para o ChatGPT)', ''] + [f'- {e}' for e in r['errors']] + ['']
    if r['warnings']:
        linhas += ['## Avisos', ''] + [f'- {w}' for w in r['warnings']] + ['']
    linhas += ['## Amostra para a auditoria do Claude', ''] + \
              [f"- {a['source_id']}: [{a['title']}]({a['url']})" for a in r['amostra_para_auditoria']] + ['']
    if r['errors']:
        linhas += ['Para corrigir: cole os erros acima no **mesmo chat** do ChatGPT e peça um novo zip com os mesmos nomes de arquivo.', '']
    return lote, '\n'.join(linhas), r['ok']


def main():
    a = argparse.ArgumentParser()
    a.add_argument('zips', nargs='+')
    a.add_argument('--saida', default='relatorios')
    args = a.parse_args()
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    for z in args.zips:
        lote, texto, ok = relatorio(Path(z))
        (saida / f"lote{lote}_{'OK' if ok else 'ERROS'}.md").write_text(texto, encoding='utf-8')
        print(texto)


if __name__ == '__main__':
    main()
