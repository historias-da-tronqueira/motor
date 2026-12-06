"""Validador dos pacotes da Fila P (pesquisa).

Uso: python validar_lote.py lote01_pesquisa.zip [--lote 01]
Saída: relatório de erros (bloqueiam o aceite) e avisos (vão para a auditoria por amostra).
Não confere se a fonte diz o que o trecho afirma — isso é a auditoria manual por amostra.
"""
import json, re, sys, zipfile, argparse, random
from collections import Counter, defaultdict

REQUIRED = ['source_records.jsonl', 'evidence_spans.jsonl', 'claim_records.jsonl', 'pauta_verdicts.jsonl']
STATUSES = {'supported', 'attested', 'disputed', 'unsupported'}  # contrato v1.1: attested = a fonte (mesmo fraca) prova que alguém diz isso
STRONG_MEDIUM = {'forte', 'media'}
CATEGORIES = {'Itã documentado', 'Fato histórico documentado', 'Interpretação de autor ou corrente', 'Lenda popular',
              'Ficção com entidade', 'Ficção original'}   # 'Fato histórico documentado' desde 06/12/2026 (lote 20)
USES = {'afirmar', 'atribuir', 'nao_usar'}
BANNED = re.compile(r'saraceni', re.I)

def load(z, name, errors):
    rows = []
    for n, line in enumerate(z.read(name).decode('utf-8-sig').splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            errors.append(f'{name}:{n} não é JSON válido')
    return rows

def find(z, name):
    hits = [n for n in z.namelist() if n.rsplit('/', 1)[-1] == name]
    return hits[0] if hits else None

def validate(path, lote, sample_rate=0.2, seed=None):
    errors, warnings = [], []
    z = zipfile.ZipFile(path)
    names = {r: find(z, r) for r in REQUIRED + [f'RELATORIO_LOTE{lote}.md']}
    for r, n in names.items():
        if not n:
            errors.append(f'arquivo ausente: {r}')
    if any(not names[r] for r in REQUIRED):
        return {'ok': False, 'errors': errors, 'warnings': warnings}
    src = load(z, names['source_records.jsonl'], errors)
    spn = load(z, names['evidence_spans.jsonl'], errors)
    clm = load(z, names['claim_records.jsonl'], errors)
    ver = load(z, names['pauta_verdicts.jsonl'], errors)

    for label, rows, key, pat in [('fonte', src, 'source_id', rf'^SRC-L{lote}-\d{{3}}$'),
                                  ('trecho', spn, 'span_id', rf'^SPN-L{lote}-\d{{3}}$'),
                                  ('afirmação', clm, 'claim_id', r'^CLM-[A-Z]\d{2}-\d{3}$')]:
        ids = [r.get(key) for r in rows]
        for i, c in Counter(ids).items():
            if c > 1:
                errors.append(f'{label} com ID repetido: {i}')
        for i in ids:
            if not i or not re.match(pat, str(i)):
                errors.append(f'{label} com ID fora do padrão: {i}')

    sources = {s['source_id']: s for s in src if 'source_id' in s}
    spans = {s['span_id']: s for s in spn if 'span_id' in s}
    for s in src:
        if not str(s.get('url', '')).startswith('http'):
            errors.append(f"{s.get('source_id')}: sem URL")
        if s.get('strength') not in {'forte', 'media', 'fraca'}:
            errors.append(f"{s.get('source_id')}: strength inválido ({s.get('strength')})")
        if s.get('source_type') in {'religious_popular', 'encyclopedia_pointer'} and s.get('strength') != 'fraca':
            warnings.append(f"{s.get('source_id')}: {s.get('source_type')} marcado como {s.get('strength')}; esperado 'fraca'")
        if not s.get('title') or 'não verificado' in str(s.get('title', '')).lower() or not s.get('author'):
            warnings.append(f"{s.get('source_id')}: título ou autor ausente/não verificado")
        # Proibido é a obra dele (ele como autor). Estudo de terceiros sobre a corrente ou sobre a trajetória dele é
        # permitido (o prompt pede isso), com aviso para a auditoria conferir que não retoma enredo nem texto dos livros.
        if BANNED.search(str(s.get('author', ''))):
            errors.append(f"{s.get('source_id')}: obra de Rubens Saraceni (proibido)")
        elif BANNED.search(json.dumps(s, ensure_ascii=False)):
            warnings.append(f"{s.get('source_id')}: fonte sobre Rubens Saraceni (conferir que não retoma enredo nem texto dos livros)")
    for s in spn:
        if s.get('source_id') not in sources:
            errors.append(f"{s.get('span_id')}: source_id inexistente {s.get('source_id')}")
        q = s.get('literal_quote')
        if q and len(q.split()) > 15:
            errors.append(f"{s.get('span_id')}: citação literal com {len(q.split())} palavras (máx. 15)")
        loc = str(s.get('locator', '')).lower()
        if s.get('page_or_section_verified') and 'não verificado' in loc:
            errors.append(f"{s.get('span_id')}: marcado como verificado, mas o localizador diz 'não verificado'")
        if not s.get('evidence_paraphrase'):
            errors.append(f"{s.get('span_id')}: sem paráfrase")
    per_pauta = defaultdict(list)
    for c in clm:
        cid = c.get('claim_id')
        per_pauta[c.get('pauta_id')].append(c)
        if c.get('status') not in STATUSES:
            errors.append(f'{cid}: status inválido {c.get("status")}')
        refs = (c.get('supports_or_context_spans') or []) + (c.get('contrary_spans') or [])
        for r in refs:
            if r not in spans:
                errors.append(f'{cid}: span inexistente {r}')
        if c.get('status') == 'supported':
            strengths = {sources.get(spans[r]['source_id'], {}).get('strength') for r in c.get('supports_or_context_spans') or [] if r in spans}
            if not strengths & STRONG_MEDIUM:
                errors.append(f'{cid}: supported sem trecho de fonte forte ou média')
        if c.get('status') == 'attested':
            if not c.get('supports_or_context_spans'):
                errors.append(f'{cid}: attested sem trecho')
            if not str(c.get('narrative_use', '')).startswith('atribuir'):
                errors.append(f'{cid}: attested exige narrative_use=atribuir')
        origem = c.get('narrative_origin')  # contrato v1.2
        if origem not in (None, 'tradicao_recolhida', 'obra_autoral'):
            errors.append(f'{cid}: narrative_origin inválido ({origem})')
        if origem == 'obra_autoral' and not c.get('protected_narrative'):
            errors.append(f'{cid}: obra autoral exige protected_narrative=true')
        if c.get('protected_narrative') and origem != 'obra_autoral':
            warnings.append(f'{cid}: protected_narrative sem narrative_origin=obra_autoral; se for mito recolhido, marcar tradicao_recolhida')
        if c.get('status') == 'disputed' and not c.get('contrary_spans'):
            warnings.append(f'{cid}: disputed sem contrary_spans')
        if c.get('narrative_use') not in USES and not str(c.get('narrative_use', '')).startswith('atribuir'):
            warnings.append(f'{cid}: narrative_use fora do vocabulário ({c.get("narrative_use")})')
        if c.get('status') in {'unsupported', 'disputed'} and c.get('narrative_use') == 'afirmar':
            errors.append(f'{cid}: {c.get("status")} com narrative_use=afirmar')
    vids = {v.get('pauta_id') for v in ver}
    for p, cs in per_pauta.items():
        if not 8 <= len(cs) <= 18:
            warnings.append(f'pauta {p}: {len(cs)} afirmações (esperado 8 a 18)')
        if p not in vids:
            errors.append(f'pauta {p}: sem linha em pauta_verdicts')
    for v in ver:
        if v.get('recommended_category') not in CATEGORIES:
            errors.append(f"veredito {v.get('pauta_id')}: categoria inválida {v.get('recommended_category')}")
        for cid in v.get('core_claim_ids') or []:
            if cid not in {c.get('claim_id') for c in clm}:
                errors.append(f"veredito {v.get('pauta_id')}: core_claim_id inexistente {cid}")
    rng = random.Random(seed)
    strong = [s for s in src if s.get('strength') in STRONG_MEDIUM]
    sample = rng.sample(strong, max(1, round(len(strong) * sample_rate))) if strong else []
    return {'ok': not errors, 'counts': {'fontes': len(src), 'trechos': len(spn), 'afirmacoes': len(clm), 'pautas': len(ver),
            'por_status': dict(Counter(c.get('status') for c in clm))},
            'errors': errors, 'warnings': warnings,
            'amostra_para_auditoria': [{'source_id': s['source_id'], 'url': s.get('url'), 'title': s.get('title')} for s in sample]}

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('zip'); ap.add_argument('--lote', default='01'); ap.add_argument('--seed', type=int, default=None)
    a = ap.parse_args()
    r = validate(a.zip, a.lote, seed=a.seed)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r['ok'] else 1)
