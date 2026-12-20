"""Apaga do canal cópias repetidas de Shorts que ainda não estrearam (pedido do Osvaldo em 20/12/2026).

Só apaga um vídeo quando tudo isto vale, conferido na hora pela API do canal:
- é do canal da Tronqueira (token conferido);
- está privado e agendado para o futuro (ainda não estreou);
- existe OUTRO vídeo do canal, já público, com a mesma chave de corte (tag) ou o mesmo título.
O original público nunca é tocado. Com --simular, só mostra o que faria.

    remover_copias.py ID [ID ...] [--simular]
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import shorts, youtube  # noqa: E402


def _quando(v):
    q = v['status'].get('publishAt')
    return datetime.fromisoformat(q.replace('Z', '+00:00')) if q else None


def motivo_para_nao_apagar(v: dict, todos: list, agora: datetime) -> str | None:
    """None quando o vídeo v é uma cópia agendada de um Short já público; senão, o motivo para não apagar."""
    st, sn = v['status'], v['snippet']
    if st.get('privacyStatus') != 'private':
        return f"está {st.get('privacyStatus')}, não privado"
    q = _quando(v)
    if not q or q <= agora:
        return 'não está agendado para o futuro'
    chave = shorts.chave_de_tags(sn.get('tags'))
    for o in todos:
        if o['id'] == v['id'] or o['status'].get('privacyStatus') != 'public':
            continue
        if (chave and shorts.chave_de_tags(o['snippet'].get('tags')) == chave) or o['snippet']['title'] == sn['title']:
            return None
    return 'não há original público com a mesma chave ou o mesmo título'


def main():
    a = argparse.ArgumentParser()
    a.add_argument('ids', nargs='+')
    a.add_argument('--simular', action='store_true')
    args = a.parse_args()
    import requests
    from publicar_shorts import envios_do_canal
    tk = youtube.token_do_canal()
    todos = envios_do_canal(tk)
    por_id = {v['id']: v for v in todos}
    agora = datetime.now(timezone.utc)
    falhou = False
    for vid in args.ids:
        v = por_id.get(vid)
        if not v:
            print(f'{vid}: não está no canal; nada feito')
            falhou = True
            continue
        motivo = motivo_para_nao_apagar(v, todos, agora)
        rotulo = f"{vid} '{v['snippet']['title']}' agendado para {v['status'].get('publishAt')}"
        if motivo:
            print(f'{rotulo}: NÃO apagado ({motivo})')
            falhou = True
            continue
        if args.simular:
            print(f'{rotulo}: seria apagado (cópia de um Short já público)')
            continue
        r = requests.delete(f'{youtube.API}/videos', params={'id': vid}, headers={'Authorization': f'Bearer {tk}'},
                            timeout=60)
        if r.status_code == 204:
            print(f'{rotulo}: APAGADO')
        else:
            print(f'{rotulo}: falha {r.status_code} {r.text[:300]}')
            falhou = True
    sys.exit(1 if falhou else 0)


if __name__ == '__main__':
    main()
