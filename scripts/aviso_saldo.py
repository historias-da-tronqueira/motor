"""Aviso de saldo antes de a produção parar (09/12/2026): Anthropic, Gemini e o teto do mês.

Sem recarga automática (decisão de 28/11), a produção só para quando um fornecedor recusa a chamada ou o livro-caixa
bate no teto. Este aviso vem antes: estima quantos longos ainda cabem em cada um e abre uma issue no repositório dos
dados quando sobrar menos de uma semana de longo diário. Fecha a issue sozinho quando o saldo volta.

Base de cada saldo: a última leitura ou recarga anotada pelo titular em docs/registros/saldo_anthropic.json (USD) e
docs/registros/saldo_gemini.json (BRL), menos o que o livro-caixa gastou com aquele fornecedor desde então. O
livro-caixa arredonda para cima, então o saldo real tende a ser um pouco maior que o estimado.

    aviso_saldo.py --banco estado/tronqueira.db [--hoje AAAA-MM-DD] [--sem-issue]
"""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

CAMBIO = float(os.environ.get('CAMBIO_USD_BRL', '5.60'))
TETO_MES_CENTAVOS = 28000   # igual a tronqueira/livro_caixa.py (13/12/2026)
DIAS_DE_AVISO = 7                 # uma semana de longo diário
TITULO = 'Aviso: saldo para a produção'
# Custo por longo quando ainda não há episódios medidos (livro-caixa de novembro): Anthropic e Gemini.
PADRAO = {'anthropic': 3.45, 'gemini': 6.90, 'total': 11.33}
FORNECEDORES = {
    'anthropic': {'registro': 'docs/registros/saldo_anthropic.json', 'moeda': 'usd', 'provedor': 'claude-%'},
    'gemini': {'registro': 'docs/registros/saldo_gemini.json', 'moeda': 'brl', 'provedor': 'gemini-%'},
}


def custo_por_longo(con, provedor_like: str | None, padrao: float, ultimos: int = 5) -> float:
    """Média em reais dos últimos longos completos (os com mais de R$ 5 no total), só do fornecedor pedido."""
    eps = [r[0] for r in con.execute(
        """SELECT substr(op_id, 1, 7) ep, SUM(cost_cents) FROM cost_events
           WHERE op_id LIKE 'EP-%' GROUP BY ep HAVING SUM(cost_cents) > 500 ORDER BY MAX(rowid) DESC LIMIT ?""",
        (ultimos,))]
    if len(eps) < 2:
        return padrao
    filtro = 'AND provider LIKE ?' if provedor_like else ''
    tot = 0
    for ep in eps:
        args = [ep + '%'] + ([provedor_like] if provedor_like else [])
        tot += con.execute(f"SELECT COALESCE(SUM(cost_cents), 0) FROM cost_events WHERE op_id LIKE ? {filtro}",
                           args).fetchone()[0]
    return max(tot / len(eps) / 100, 0.01)


def saldo_fornecedor(con, nome: str, raiz: Path = RAIZ) -> dict | None:
    f = FORNECEDORES[nome]
    arq = raiz / f['registro']
    if not arq.exists():
        return None
    reg = json.loads(arq.read_text(encoding='utf-8'))
    base = max(reg['recargas'], key=lambda r: r['quando'])
    centavos = con.execute(
        """SELECT COALESCE(SUM(CASE WHEN status='ok' THEN cost_cents
                                    WHEN status IN ('pending','unknown') THEN estimate_cents ELSE 0 END), 0)
           FROM operations WHERE provider LIKE ? AND created_at >= ?""", (f['provedor'], base['quando'])).fetchone()[0]
    gasto_brl = centavos / 100
    saldo_brl = (base['usd'] * CAMBIO if f['moeda'] == 'usd' else base['brl']) - gasto_brl
    por_longo = custo_por_longo(con, f['provedor'], PADRAO[nome])
    return {'fornecedor': nome, 'base': base, 'saldo_brl': round(saldo_brl, 2),
            'saldo_moeda': round(saldo_brl / CAMBIO, 2) if f['moeda'] == 'usd' else round(saldo_brl, 2),
            'moeda': f['moeda'], 'custo_por_longo_brl': round(por_longo, 2),
            'longos_restantes': max(int(saldo_brl // por_longo), 0)}


def teto(con, hoje: date) -> dict:
    mes = hoje.strftime('%Y-%m')
    gasto = con.execute("""SELECT COALESCE(SUM(cost_cents), 0) FROM cost_events
                           WHERE op_id NOT LIKE 'LIVRO-%' AND substr(at, 1, 7) = ?""", (mes,)).fetchone()[0]
    por_longo = custo_por_longo(con, None, PADRAO['total'])
    sobra = (TETO_MES_CENTAVOS - gasto) / 100
    return {'fornecedor': 'teto do mês', 'gasto_brl': gasto / 100, 'saldo_brl': round(sobra, 2),
            'custo_por_longo_brl': round(por_longo, 2), 'longos_restantes': max(int(sobra // por_longo), 0)}


def avaliar(con, hoje: date, raiz: Path = RAIZ) -> dict:
    itens = [x for x in (saldo_fornecedor(con, 'anthropic', raiz), saldo_fornecedor(con, 'gemini', raiz)) if x]
    itens.append(teto(con, hoje))
    curtos = [i for i in itens if i['longos_restantes'] < DIAS_DE_AVISO]
    return {'itens': itens, 'avisar': bool(curtos), 'curtos': curtos}


def _r(v: float) -> str:
    return f'{v:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def texto(r: dict) -> str:
    linhas = ['Estimativa pelo livro-caixa, com longo diário (um por dia):', '']
    for i in r['itens']:
        if i['fornecedor'] == 'teto do mês':
            linhas.append(f"- **Teto do mês (R$ 160):** gastos R$ {_r(i['gasto_brl'])}; sobram R$ {_r(i['saldo_brl'])}, "
                          f"cerca de **{i['longos_restantes']} longos** a R$ {_r(i['custo_por_longo_brl'])}.")
        else:
            moeda = 'US$' if i['moeda'] == 'usd' else 'R$'
            linhas.append(f"- **{i['fornecedor'].capitalize()}:** saldo estimado {moeda} {_r(i['saldo_moeda'])}, cerca de "
                          f"**{i['longos_restantes']} longos** a R$ {_r(i['custo_por_longo_brl'])} cada "
                          f"(base: {i['base'].get('obs') or i['base']['quando']}).")
    linhas += ['', 'Recarga é decisão do titular (sem recarga automática). Depois de recarregar, anote o valor em '
               '`docs/registros/saldo_<fornecedor>.json` (ou peça ao Claude) para a estimativa recomeçar da leitura nova.']
    return '\n'.join(linhas)


def _gh(*args):
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True, text=True).stdout


def issue(r: dict) -> str | None:
    from tronqueira.config import repo_dados
    repo = repo_dados()
    abertas = [i for i in json.loads(_gh(f'repos/{repo}/issues?state=open&per_page=50') or '[]')
               if i.get('title') == TITULO and 'pull_request' not in i]
    if r['avisar'] and not abertas:
        _gh(f'repos/{repo}/issues', '-f', f'title={TITULO}', '-f', f'body={texto(r)}')
        return 'aberta'
    if not r['avisar'] and abertas:
        for i in abertas:
            _gh(f"repos/{repo}/issues/{i['number']}/comments", '-f', f"body=Saldo recuperado.\n\n{texto(r)}")
            _gh('-X', 'PATCH', f"repos/{repo}/issues/{i['number']}", '-f', 'state=closed')
        return 'fechada'
    return None


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--hoje')
    a.add_argument('--sem-issue', action='store_true')
    args = a.parse_args()
    hoje = date.fromisoformat(args.hoje) if args.hoje else date.today()
    con = sqlite3.connect(args.banco)
    r = avaliar(con, hoje)
    print(texto(r))
    if not args.sem_issue:
        print('issue:', issue(r))


if __name__ == '__main__':
    main()
