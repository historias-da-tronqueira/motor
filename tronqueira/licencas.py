"""Licença por arquivo de som e trilha (auditoria S06-17).

Os créditos (assets/*/CREDITOS.json) já dizem de onde veio cada arquivo. Este módulo amarra o crédito ao arquivo que
está no repositório e guarda a prova, em data/licencas_ativos.json, um registro por arquivo:
- arquivo, sha256 e tamanho do arquivo que a automação usa (o derivado, já cortado e normalizado);
- origem (URL), autor, id no Freesound e licença declarada nos créditos;
- adicionado_em (data do commit que trouxe o arquivo) e conferido_em/licenca_na_fonte (a licença que a API do
  Freesound devolve hoje para aquele id).

`verificar` roda nos testes, sem rede: todo arquivo de assets/sons e assets/trilhas precisa ter crédito e registro
com o mesmo sha256, e a licença precisa ser CC0. Arquivo novo sem crédito ou com licença diferente quebra o CI. CC0
é irrevogável: se a fonte trocar a licença ou o som sumir depois, vale a licença da data de entrada, e o registro
guarda essa data e a conferência mais recente.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REGISTRO = RAIZ / 'data' / 'licencas_ativos.json'
CANDIDATAS = RAIZ / 'data' / 'trilhas_candidatas.json'      # faixas sem direito provado: fora da biblioteca
CC0 = 'http://creativecommons.org/publicdomain/zero/1.0/'
PASTAS = {'sons': RAIZ / 'assets' / 'sons', 'trilhas': RAIZ / 'assets' / 'trilhas'}


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _cc0(licenca: str | None) -> bool:
    l = (licenca or '').strip().lower().rstrip('/')
    return l in (CC0.rstrip('/'), 'https://creativecommons.org/publicdomain/zero/1.0', 'cc0', 'creative commons 0')


def creditos() -> dict:
    """caminho relativo do arquivo -> crédito."""
    out = {}
    sons = json.loads((PASTAS['sons'] / 'CREDITOS.json').read_text(encoding='utf-8'))['sons']
    for chave, c in sons.items():
        out[f'assets/sons/{chave}.mp3'] = c
    trilhas = json.loads((PASTAS['trilhas'] / 'CREDITOS.json').read_text(encoding='utf-8'))
    for chave, c in trilhas.items():
        out[f'assets/trilhas/{chave}.mp3'] = c
    return out


def arquivos() -> list[Path]:
    return sorted(p for pasta in PASTAS.values() for p in pasta.rglob('*') if p.suffix.lower() in ('.mp3', '.wav', '.ogg'))


def adicionado_em(rel: str) -> str | None:
    """Data (AAAA-MM-DD) do commit que trouxe o arquivo; None fora de um clone completo."""
    try:
        r = subprocess.run(['git', 'log', '--diff-filter=A', '--follow', '--format=%cs', '--', rel],
                           cwd=RAIZ, capture_output=True, text=True, timeout=30)
        datas = r.stdout.split()
        return datas[-1] if datas else None
    except (OSError, subprocess.SubprocessError):
        return None


def montar(anterior: dict | None = None) -> dict:
    """Registro atual a partir dos arquivos e dos créditos, preservando conferências online já feitas."""
    anterior = anterior or {}
    cred = creditos()
    reg = {}
    for p in arquivos():
        rel = p.relative_to(RAIZ).as_posix()
        c = cred.get(rel, {})
        velho = anterior.get(rel, {})
        reg[rel] = {
            'sha256': _sha256(p), 'bytes': p.stat().st_size,
            'origem': c.get('url'), 'autor': c.get('autor'), 'freesound_id': c.get('freesound_id'),
            'nome_na_fonte': c.get('nome'), 'licenca': c.get('licenca'),
            'adicionado_em': velho.get('adicionado_em') or adicionado_em(rel),
            'conferido_em': velho.get('conferido_em'), 'licenca_na_fonte': velho.get('licenca_na_fonte'),
            'situacao_na_fonte': velho.get('situacao_na_fonte'),
        }
    return reg


def verificar(registro: dict | None = None) -> list[str]:
    """Erros sem rede: arquivo sem crédito, licença que não é CC0, registro desatualizado ou faltando."""
    if registro is None:
        registro = json.loads(REGISTRO.read_text(encoding='utf-8')) if REGISTRO.exists() else {}
    cred = creditos()
    cand = json.loads(CANDIDATAS.read_text(encoding='utf-8')) if CANDIDATAS.exists() else {}
    bloqueados = {c[k] for c in cand.values() for k in ('sha256', 'original_sha256') if c.get(k)}
    erros = []
    presentes = set()
    for p in arquivos():
        rel = p.relative_to(RAIZ).as_posix()
        presentes.add(rel)
        if bloqueados and _sha256(p) in bloqueados:
            erros.append(f'{rel}: é uma trilha candidata, sem direito provado (data/trilhas_candidatas.json)')
        c = cred.get(rel)
        if not c:
            erros.append(f'{rel}: sem crédito em CREDITOS.json')
            continue
        if not _cc0(c.get('licenca')):
            erros.append(f'{rel}: licença {c.get("licenca")!r} não é CC0')
        if not c.get('url') or not c.get('autor'):
            erros.append(f'{rel}: crédito sem URL ou sem autor')
        r = registro.get(rel)
        if not r:
            erros.append(f'{rel}: fora de data/licencas_ativos.json (rode scripts/licencas.py --atualizar)')
        elif r.get('sha256') != _sha256(p):
            erros.append(f'{rel}: o arquivo mudou e o registro não (sha256 diferente)')
        if r and r.get('situacao_na_fonte') == 'licenca_diferente':
            erros.append(f'{rel}: a fonte hoje mostra outra licença ({r.get("licenca_na_fonte")}); conferir a data de entrada')
    for rel in cred:
        if rel not in presentes:
            erros.append(f'{rel}: crédito sem arquivo')
    for rel in registro:
        if rel not in presentes:
            erros.append(f'{rel}: registro de arquivo que não existe mais')
    return erros


def conferir_na_fonte(registro: dict, consultar, hoje: str) -> dict:
    """Atualiza licenca_na_fonte/situacao_na_fonte com a API do Freesound. `consultar(id)` devolve o JSON do som
    (com 'license') ou None quando o som não existe mais (404)."""
    for rel, r in registro.items():
        fid = r.get('freesound_id')
        if not fid:
            continue
        dados = consultar(fid)
        r['conferido_em'] = hoje
        if dados is None:
            r['licenca_na_fonte'], r['situacao_na_fonte'] = None, 'removido_da_fonte'
        else:
            r['licenca_na_fonte'] = dados.get('license')
            r['situacao_na_fonte'] = 'ok' if _cc0(dados.get('license')) else 'licenca_diferente'
    return registro
