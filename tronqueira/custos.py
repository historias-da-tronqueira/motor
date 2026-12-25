"""Custo do mês para o relatório semanal (auditoria S15-13, S15-20, S15-21, S20-02): por fornecedor, por episódio
aprovado contando o que se perdeu nos reprovados, projeção até o fim do mês e operações acima da estimativa."""
import calendar
from datetime import date

ESTOURO = 1.2
APROVADOS = ('VALIDADO',)


def _reais(c) -> str:
    return f'R$ {c / 100:.2f}'.replace('.', ',')


def do_mes(con, hoje: date) -> dict:
    ini = hoje.replace(day=1).isoformat()
    ops = [tuple(r) for r in con.execute(
        """SELECT op_id, provider, CASE WHEN status='ok' THEN cost_cents ELSE estimate_cents END, estimate_cents, status
           FROM operations WHERE created_at >= ? AND status IN ('ok','pending','unknown') AND op_id NOT LIKE 'LIVRO-%'""",
        (ini,))]
    estados = {r[0]: r[1] for r in con.execute('SELECT episode_id, state FROM episodes')}
    forn, eps = {}, {}
    for op, p, custo, _, _ in ops:
        forn[p] = forn.get(p, 0) + (custo or 0)
        ep = op.split(':')[0]
        if ep in estados:
            eps[ep] = eps.get(ep, 0) + (custo or 0)
    total = sum(forn.values())
    ok = sorted(v for e, v in eps.items() if estados[e] in APROVADOS)
    perdido = {e: v for e, v in eps.items() if estados[e] not in APROVADOS}
    dias = calendar.monthrange(hoje.year, hoje.month)[1]
    return {'total': total, 'fornecedores': forn, 'aprovados': len(ok), 'perdido': perdido,
            'por_aprovado': (sum(ok) + sum(perdido.values())) / len(ok) if ok else None,
            'p90': ok[min(len(ok) - 1, int(0.9 * len(ok)))] if ok else None,
            'projecao': total / hoje.day * dias,
            'acima': sorted(((op, c, e) for op, _, c, e, s in ops if s == 'ok' and e and c > ESTOURO * e and c - e >= 5),
                            key=lambda x: x[2] - x[1])[:5]}


def resumo(con, hoje: date, teto: int) -> list:
    d = do_mes(con, hoje)
    if not d['total']:
        return ['Sem gasto de API no mês.']
    L = [f"- **Gasto do mês:** {_reais(d['total'])} de {_reais(teto)}. No ritmo atual, {_reais(d['projecao'])} até o fim do mês"
         + (' (**passa do teto**).' if d['projecao'] > teto else '.')]
    if d['por_aprovado'] is not None:
        L.append(f"- **Por episódio pronto:** {_reais(d['por_aprovado'])}, já com o que os reprovados gastaram "
                 f"({d['aprovados']} prontos; 9 em cada 10 custaram até {_reais(d['p90'])}).")
    if d['perdido']:
        L.append(f"- **Parado em episódio não aprovado:** {_reais(sum(d['perdido'].values()))} ("
                 + ', '.join(f'{e} {_reais(v)}' for e, v in sorted(d['perdido'].items(), key=lambda x: -x[1])[:6]) + ').')
    L.append('- **Por modelo:** ' + ', '.join(f'{p} {_reais(v)}' for p, v in sorted(d['fornecedores'].items(), key=lambda x: -x[1])) + '.')
    if d['acima']:
        L.append('- **Custou mais de 20% acima do previsto:** ' + ', '.join(f'{op} ({_reais(c)}, previsto {_reais(e)})' for op, c, e in d['acima']) + '.')
    return L
