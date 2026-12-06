"""Importa para o banco os pacotes de pesquisa aceitos da fila P.

Só entra pacote que passa no validador sem erro. A importação é idempotente: importar o
mesmo lote duas vezes atualiza os registros, não duplica.
"""
import json
import zipfile
from pathlib import Path
from .validar_lote import validate, find


class PacoteRecusado(ValueError):
    pass


def _linhas(z, nome):
    return [json.loads(l) for l in z.read(find(z, nome)).decode('utf-8-sig').splitlines() if l.strip()]


def importar_lote(con, caminho_zip: str, lote: str) -> dict:
    r = validate(caminho_zip, lote)
    if not r['ok']:
        raise PacoteRecusado(f'lote {lote} reprovado no validador: {r["errors"][:5]}')
    z = zipfile.ZipFile(caminho_zip)
    for s in _linhas(z, 'source_records.jsonl'):
        con.execute("""INSERT INTO sources (source_id, lote, title, author, url, source_type, strength, rights_note, raw_json)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(source_id) DO UPDATE SET title=excluded.title, author=excluded.author, url=excluded.url,
                         source_type=excluded.source_type, strength=excluded.strength, rights_note=excluded.rights_note,
                         raw_json=excluded.raw_json""",
                    (s['source_id'], lote, s.get('title'), s.get('author'), s['url'], s.get('source_type'),
                     s['strength'], s.get('rights_note'), json.dumps(s, ensure_ascii=False)))
    for s in _linhas(z, 'evidence_spans.jsonl'):
        con.execute("""INSERT INTO evidence_spans (span_id, source_id, locator, verified, paraphrase, raw_json)
                       VALUES (?,?,?,?,?,?)
                       ON CONFLICT(span_id) DO UPDATE SET locator=excluded.locator, verified=excluded.verified,
                         paraphrase=excluded.paraphrase, raw_json=excluded.raw_json""",
                    (s['span_id'], s['source_id'], s.get('locator'), int(bool(s.get('page_or_section_verified'))),
                     s['evidence_paraphrase'], json.dumps(s, ensure_ascii=False)))
    for c in _linhas(z, 'claim_records.jsonl'):
        spans = (c.get('supports_or_context_spans') or []) + (c.get('contrary_spans') or [])
        con.execute("""INSERT INTO claims (claim_id, pauta_id, proposition, status, narrative_use, sensitivity,
                                           protected_narrative, narrative_origin, span_ids, raw_json)
                       VALUES (?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(claim_id) DO UPDATE SET proposition=excluded.proposition, status=excluded.status,
                         narrative_use=excluded.narrative_use, sensitivity=excluded.sensitivity,
                         protected_narrative=excluded.protected_narrative, narrative_origin=excluded.narrative_origin, span_ids=excluded.span_ids, raw_json=excluded.raw_json""",
                    (c['claim_id'], c['pauta_id'], c['proposition'], c['status'], str(c.get('narrative_use', 'nao_usar')),
                     c.get('sensitivity'), int(bool(c.get('protected_narrative'))), c.get('narrative_origin'), json.dumps(spans), json.dumps(c, ensure_ascii=False)))
    for v in _linhas(z, 'pauta_verdicts.jsonl'):
        con.execute("""INSERT INTO pauta_verdicts (pauta_id, lote, category, premise, cautions, raw_json) VALUES (?,?,?,?,?,?)
                       ON CONFLICT(pauta_id) DO UPDATE SET lote=excluded.lote, category=excluded.category, premise=excluded.premise,
                         cautions=excluded.cautions, raw_json=excluded.raw_json""",
                    (v['pauta_id'], lote, v['recommended_category'], v.get('premise_adjusted'), v.get('narration_cautions'),
                     json.dumps(v, ensure_ascii=False)))
        # o veredito da pesquisa manda na categoria da pauta
        con.execute('UPDATE topics SET category = ? WHERE pauta_id = ?', (v['recommended_category'], v['pauta_id']))
    con.commit()
    return r['counts']


def importar_pautas(con, caminho_jsonl: str) -> int:
    n = 0
    for linha in Path(caminho_jsonl).read_text(encoding='utf-8').splitlines():
        if not linha.strip():
            continue
        p = json.loads(linha)
        con.execute("""INSERT INTO topics (pauta_id, linha, tradicao, protagonista, titulo, category, estrutura, abertura)
                       VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(pauta_id) DO NOTHING""",
                    (p['pauta_id'], p['linha'], p.get('tradicao'), p['protagonista'], p['titulo'], p['categoria'],
                     p.get('estrutura'), p.get('abertura')))
        n += 1
    con.commit()
    return n
