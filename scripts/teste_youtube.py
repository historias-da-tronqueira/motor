"""Confere as credenciais do YouTube: canal certo, leitura de métricas. Não envia nada."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import youtube  # noqa: E402

tk = youtube.token()
c = youtube.meu_canal(tk)
print('CANAL', c.get('id'), c.get('snippet', {}).get('title'), c.get('snippet', {}).get('customUrl'), c.get('statistics'))
hoje = date.today()
try:
    r = youtube.get(youtube.ANALYTICS, {'ids': 'channel==MINE', 'startDate': str(hoje - timedelta(days=28)),
                                        'endDate': str(hoje), 'metrics': 'views,estimatedMinutesWatched'}, tk)
    print('ANALYTICS OK', r.get('rows'))
except Exception as e:   # noqa: BLE001
    print('ANALYTICS ERRO', e)
