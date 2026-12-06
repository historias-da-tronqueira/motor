"""Backup do banco de estado e teste de restauração (auditoria S17-13, S20-18, S20-34).

O banco mora na branch `estado` do GitHub (com histórico de versões). Isso não protege contra perder o próprio
GitHub, a conta ou a branch inteira, então toda semana sai uma cópia verificável para fora:

- `fotografar`: cópia consistente (API de backup do SQLite, não cópia de arquivo), comprimida, com SHA-256 e um
  manifesto (contagem de linhas por tabela, esquema e o commit da branch de origem);
- `testar_restauracao`: a partir só do arquivo e do manifesto, confere o SHA-256, descomprime, roda
  integrity_check, confere que as tabelas críticas existem e que as contagens batem com o manifesto.

RPO (perda máxima aceita): 1 semana. RTO (tempo para voltar): minutos — restaurar é baixar o arquivo, testar e
gravar com `estado.sh gravar` numa branch nova.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# sem estas o canal não sabe o que gastou, o que produziu nem o que publicou
CRITICAS = ('cost_events', 'operations', 'episodes', 'episode_events', 'script_versions', 'topics', 'claims',
            'sources')


def _contagens(con) -> dict:
    tabelas = [t for (t,) in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tabelas}


def _esquema(con) -> str:
    sql = '\n'.join(s for (s,) in con.execute(
        "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type, name"))
    return hashlib.sha256(sql.encode('utf-8')).hexdigest()[:16]


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, 'rb') as f:
        for bloco in iter(lambda: f.read(1 << 20), b''):
            h.update(bloco)
    return h.hexdigest()


def fotografar(banco: Path, destino: Path, origem: str = '', agora: datetime | None = None) -> dict:
    """Grava destino/estado-AAAAMMDDTHHMMZ.db.gz e o manifesto .json ao lado. Devolve o manifesto."""
    agora = agora or datetime.now(timezone.utc)
    destino.mkdir(parents=True, exist_ok=True)
    nome = f"estado-{agora.strftime('%Y%m%dT%H%MZ')}"
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / 'copia.db'
        src = sqlite3.connect(f'file:{banco}?mode=ro', uri=True)
        dst = sqlite3.connect(copia)
        src.backup(dst)                       # cópia consistente mesmo se alguém estiver escrevendo
        src.close()
        if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise RuntimeError('o banco de origem não passou no integrity_check; backup não feito')
        contagens, esquema = _contagens(dst), _esquema(dst)
        dst.close()
        arq = destino / f'{nome}.db.gz'
        with open(copia, 'rb') as f, gzip.open(arq, 'wb', compresslevel=9) as g:
            g.write(f.read())
    faltam = [t for t in CRITICAS if t not in contagens]
    if faltam:
        raise RuntimeError(f'tabelas críticas ausentes no banco de origem: {faltam}')
    manifesto = {'arquivo': arq.name, 'sha256': sha256(arq), 'bytes': arq.stat().st_size,
                 'feito_em': agora.isoformat(), 'origem': origem, 'esquema': esquema, 'contagens': contagens}
    (destino / f'{nome}.json').write_text(json.dumps(manifesto, ensure_ascii=False, indent=1), encoding='utf-8')
    return manifesto


def testar_restauracao(arquivo: Path, manifesto: dict, restaurar_em: Path | None = None) -> dict:
    """Restaura numa pasta temporária (ou em `restaurar_em`) e confere tudo contra o manifesto.
    Devolve {'ok', 'erros', 'contagens'}; nunca toca no banco em produção."""
    erros = []
    if sha256(arquivo) != manifesto['sha256']:
        return {'ok': False, 'erros': ['SHA-256 do arquivo não bate com o manifesto: arquivo corrompido'],
                'contagens': {}}
    with tempfile.TemporaryDirectory() as tmp:
        alvo = Path(restaurar_em) if restaurar_em else Path(tmp) / 'restaurado.db'
        with gzip.open(arquivo, 'rb') as g, open(alvo, 'wb') as f:
            f.write(g.read())
        con = sqlite3.connect(alvo)
        if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            erros.append('integrity_check falhou no banco restaurado')
        contagens = _contagens(con)
        for t in CRITICAS:
            if t not in contagens:
                erros.append(f'tabela crítica ausente: {t}')
        for t, n in manifesto['contagens'].items():
            if contagens.get(t) != n:
                erros.append(f'{t}: manifesto diz {n} linhas, restaurado tem {contagens.get(t)}')
        if _esquema(con) != manifesto['esquema']:
            erros.append('esquema restaurado difere do manifesto')
        con.close()
    return {'ok': not erros, 'erros': erros, 'contagens': contagens}


def comparar_com_atual(manifesto: dict, banco_atual: Path) -> list:
    """Avisos (não erros) de quanto o backup está atrás do banco atual: tabelas que encolheram são suspeitas."""
    con = sqlite3.connect(f'file:{banco_atual}?mode=ro', uri=True)
    atual = _contagens(con)
    con.close()
    avisos = []
    for t, n in manifesto['contagens'].items():
        if t in atual and atual[t] < n:
            avisos.append(f'{t}: o banco atual tem MENOS linhas ({atual[t]}) que o backup ({n}) — conferir perda')
    return avisos
