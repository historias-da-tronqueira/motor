"""Interruptor central: docs/pausa.json (auditoria S17-32). O titular pede "pausa" e um arquivo só para tudo."""
import json
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parents[1] / 'docs' / 'pausa.json'


def motivo(arquivo=None):
    """Texto do motivo quando está pausado; None quando está tudo ligado. Arquivo ausente = ligado; arquivo ilegível =
    pausado (na dúvida, não publica)."""
    arq = Path(arquivo or ARQUIVO)
    if not arq.exists():
        return None
    try:
        d = json.loads(arq.read_text(encoding='utf-8'))
        ligado = d['pausado'] is False
    except (ValueError, KeyError, TypeError, OSError):
        return 'docs/pausa.json ilegível'
    return None if ligado else (d.get('motivo') or 'pedido do titular')


def parar_se_pausado(quem: str) -> None:
    m = motivo()
    if m:
        print(f'PAUSADO ({m}): {quem} não faz nada')
        raise SystemExit(0)
