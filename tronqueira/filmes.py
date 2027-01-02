"""Filmes: uma entidade contada por inteiro, em ~30 min e 7 capítulos, a partir de dossiês que o acervo já tem.

02/01/2027: no canal Lendas da Umbanda, criado em 19/11/2026 e também narrado por IA, os vídeos de 4 a 5 min têm mediana de
338 views, os de 9 min, 1.534, e os de 36 a 44 min, 21.705. Os dados ficam em data/filmes.json.

O filme é um episódio comum: mesmos portões, mesma voz, mesmo render. Muda a duração, o número de atos (um por capítulo) e as
afirmações, que vêm de mais de uma pauta."""
import json
from datetime import datetime, timedelta
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parents[1] / 'data' / 'filmes.json'


def carregar(arquivo=None) -> dict:
    arq = Path(arquivo or ARQUIVO)
    return json.loads(arq.read_text(encoding='utf-8')) if arq.exists() else {}


def da_pauta(pauta_id: str) -> dict | None:
    return next((f for f in carregar().get('filmes') or [] if f['pauta'] == pauta_id), None)


def pautas(pauta_id: str) -> list:
    """A pauta e, se ela é de um filme, as outras cujas afirmações ele também pode usar."""
    return [pauta_id, *((da_pauta(pauta_id) or {}).get('outras') or [])]


def onde(pauta_id: str) -> tuple:
    """(trecho SQL, parâmetros) para buscar as afirmações de todas as pautas do filme."""
    ps = pautas(pauta_id)
    return f"pauta_id IN ({','.join('?' * len(ps))})", ps


def minutos(pauta_id: str) -> int | None:
    return carregar().get('minutos') if da_pauta(pauta_id) else None


def autorizado(cfg=None) -> bool:
    return bool((cfg if cfg is not None else carregar()).get('autorizado_em'))


def teto(con, episodio: str) -> int | None:
    """Teto em centavos do episódio que é filme, só depois do sim do titular. Sem ele vale o teto comum."""
    cfg = carregar()
    if not autorizado(cfg):
        return None
    r = con.execute('SELECT pauta_id FROM episodes WHERE episode_id = ?', (episodio,)).fetchone()
    return cfg.get('teto_centavos') if r and da_pauta(r[0]) else None


def reservadas() -> set:
    """Pautas que só saem como filme: o robô não pode gastá-las num episódio de 11 min."""
    return {f['pauta'] for f in carregar().get('filmes') or []}


def da_vez(con, agora: datetime) -> str | None:
    """Pauta do próximo filme: autorizado, o anterior já terminou e faz `intervalo_dias` que ele foi aberto."""
    cfg = carregar()
    if not autorizado(cfg):
        return None
    feitos = {r[0]: (r[1], r[2]) for r in con.execute('SELECT pauta_id, state, created_at FROM episodes ORDER BY episode_id')}
    abertos = [feitos[f['pauta']] for f in cfg['filmes'] if f['pauta'] in feitos]
    if any(estado not in ('VALIDADO', 'BLOQUEADO') for estado, _ in abertos):
        return None
    limite = (agora - timedelta(days=cfg.get('intervalo_dias') or 7)).date().isoformat()
    if any(str(criado)[:10] > limite for _, criado in abertos):
        return None
    return next((f['pauta'] for f in cfg['filmes'] if f['pauta'] not in feitos), None)
