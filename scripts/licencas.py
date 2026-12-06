"""Registro de licença por arquivo de som e trilha (auditoria S06-17).

    licencas.py --atualizar     # refaz data/licencas_ativos.json a partir dos arquivos e créditos
    licencas.py --verificar     # sai com 1 se houver arquivo sem crédito, sem CC0 ou fora do registro
    licencas.py --na-fonte      # confere a licença atual de cada id na API do Freesound (FREESOUND_API_KEY)
"""
import argparse
import json
import os
import sys
import time
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import licencas as L  # noqa: E402


def _consultar_freesound(chave):
    import requests

    def consultar(fid):
        for tentativa in range(3):
            r = requests.get(f'https://freesound.org/apiv2/sounds/{fid}/',
                             params={'fields': 'id,license,username,name', 'token': chave}, timeout=30)
            if r.status_code == 404:
                return None
            if r.status_code in (429, 500, 502, 503) and tentativa < 2:
                time.sleep(5 * (tentativa + 1))
                continue
            r.raise_for_status()
            return r.json()
    return consultar


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--atualizar', action='store_true')
    a.add_argument('--verificar', action='store_true')
    a.add_argument('--na-fonte', action='store_true')
    args = a.parse_args()
    anterior = json.loads(L.REGISTRO.read_text(encoding='utf-8')) if L.REGISTRO.exists() else {}
    reg = anterior
    if args.atualizar or args.na_fonte:
        reg = L.montar(anterior)
    if args.na_fonte:
        chave = os.environ.get('FREESOUND_API_KEY')
        if not chave:
            raise SystemExit('FREESOUND_API_KEY ausente')
        reg = L.conferir_na_fonte(reg, _consultar_freesound(chave), date.today().isoformat())
        removidos = [r for r, v in reg.items() if v.get('situacao_na_fonte') == 'removido_da_fonte']
        for r in removidos:
            print(f'AVISO {r}: o som não existe mais na fonte; vale a licença CC0 da data de entrada '
                  f'({reg[r].get("adicionado_em")})')
    if args.atualizar or args.na_fonte:
        L.REGISTRO.write_text(json.dumps(reg, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        print(f'{len(reg)} arquivos no registro')
    erros = L.verificar(reg)
    for e in erros:
        print('ERRO', e)
    if args.verificar and erros:
        sys.exit(1)
    if not erros:
        print('licenças conferidas: todo arquivo tem crédito CC0 e registro com o mesmo sha256')


if __name__ == '__main__':
    main()
