"""Leitura dos relatórios diários de alcance já gerados pela YouTube Reporting API."""
import csv
import io
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from math import isfinite
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import requests

from . import youtube

API = 'https://youtubereporting.googleapis.com/v1'
FUSO_RELATORIO = ZoneInfo('America/Los_Angeles')


def baixar_csv(url, token):
    if urlsplit(url).netloc != 'youtubereporting.googleapis.com' or urlsplit(url).scheme != 'https':
        raise ValueError('Origem inesperada no relatório do YouTube')
    resposta = requests.get(url, headers={'Authorization': f'Bearer {token}'}, timeout=60)
    resposta.raise_for_status()
    return resposta.content.decode('utf-8-sig')


class AlcanceMiniaturas:
    def __init__(self, token, get=youtube.get, baixar=baixar_csv):
        self.token = token
        self.get = get
        self.baixar = baixar

    def _listar(self, caminho, chave, **params):
        while True:
            pagina = self.get(f'{API}/{caminho}', params, self.token)
            yield from pagina.get(chave, [])
            if not pagina.get('nextPageToken'):
                return
            params['pageToken'] = pagina['nextPageToken']

    @lru_cache(maxsize=1)
    def _jobs(self):
        try:
            return [job['id'] for job in self._listar('jobs', 'jobs')
                    if job.get('reportTypeId') == 'channel_reach_basic_a1']
        except HTTPError as erro:
            if erro.code != 403:
                raise
            print('T1: leitura dos relatórios de alcance indisponível (HTTP 403).', flush=True)
            return []

    @lru_cache(maxsize=64)
    def _dia(self, dia):
        inicio = datetime.combine(dia, time.min, FUSO_RELATORIO)
        candidatos = []
        for job in self._jobs():
            for rel in self._listar(f'jobs/{quote(job, safe="")}/reports', 'reports',
                                    startTimeAtOrAfter=inicio.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                    startTimeBefore=(inicio + timedelta(days=1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")):
                if datetime.fromisoformat(rel['startTime'].replace('Z', '+00:00')) == inicio:
                    candidatos.append(rel)
        if not candidatos:
            return {}
        ultimo = max(candidatos, key=lambda r: datetime.fromisoformat(r['createTime'].replace('Z', '+00:00')))
        valores = {}
        for linha in csv.DictReader(io.StringIO(self.baixar(ultimo['downloadUrl'], self.token))):
            if linha['date'].replace('-', '') != dia.strftime('%Y%m%d'):
                continue
            imp = linha['video_thumbnail_impressions']
            ctr = linha['video_thumbnail_impressions_ctr']
            if imp and ctr:
                imp, ctr = int(imp), float(ctr)
                if imp >= 0 and isfinite(ctr) and 0 <= ctr <= 100:
                    valores[linha['video_id']] = (imp, ctr)
        return valores

    def janela(self, video_id, inicio, fim):
        impressoes = 0
        soma_ponderada = 0.0
        dia = inicio
        while dia <= fim:
            observado = self._dia(dia).get(video_id)
            if observado is None:
                return None
            imp, ctr = observado
            impressoes += imp
            soma_ponderada += imp * ctr
            dia += timedelta(days=1)
        if impressoes:
            return impressoes, soma_ponderada / impressoes
        return None
