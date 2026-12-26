"""Apaga do canal cópias repetidas de Shorts que ainda não estrearam (pedido do titular em 20/12/2026).

Só apaga um vídeo quando tudo isto vale, conferido na hora pela API do canal:
- é do canal da Tronqueira (token conferido);
- está privado e agendado para o futuro (ainda não estreou);
- existe OUTRO vídeo do canal, já público, com a mesma chave de corte (tag) ou o mesmo título.
O original público nunca é tocado. Com --simular, só mostra o que faria.

    remover_copias.py ID [ID ...] [--simular]

Cópia que já estreou (autorização do titular em 26/12/2026) exige o par explícito, com o original:

    remover_copias.py --publicas COPIA=ORIGINAL [COPIA=ORIGINAL ...] [--simular]

Só apaga se os dois forem do canal e públicos, com a mesma chave ou o mesmo título, e o original for mais antigo.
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


def motivo_para_nao_apagar_publica(copia: dict | None, original: dict | None, canal: str) -> str | None:
    """None quando `copia` é repetição pública de `original`, que fica no ar; senão, o motivo para não apagar."""
    if not copia or not original:
        return 'cópia ou original não encontrado'
    if copia['id'] == original['id']:
        return 'cópia e original são o mesmo vídeo'
    for nome, v in (('cópia', copia), ('original', original)):
        if v['snippet'].get('channelId') != canal:
            return f'{nome} não é do canal'
        if v['status'].get('privacyStatus') != 'public':
            return f"{nome} está {v['status'].get('privacyStatus')}, não público"
    chave = shorts.chave_de_tags(copia['snippet'].get('tags'))
    if not (chave and shorts.chave_de_tags(original['snippet'].get('tags')) == chave) \
            and copia['snippet']['title'] != original['snippet']['title']:
        return 'chave e título diferentes'
    if original['snippet']['publishedAt'] >= copia['snippet']['publishedAt']:
        return 'o original indicado não é o mais antigo'
    return None


def remover_publicas(pares: list, simular: bool) -> bool:
    """Lê cópia e original direto pelo id (a lista de envios omite vídeos). Devolve True se algum par não foi apagado."""
    import requests
    tk = youtube.token_do_canal()
    canal = youtube.get(f'{youtube.API}/channels', {'part': 'id', 'mine': 'true'}, tk)['items'][0]['id']
    falhou = False
    for par in pares:
        ids = par.split('=')
        r = youtube.get(f'{youtube.API}/videos', {'part': 'snippet,status', 'id': ','.join(ids)}, tk) if len(ids) == 2 else {}
        por_id = {v['id']: v for v in r.get('items', [])}
        motivo = ('use COPIA=ORIGINAL' if len(ids) != 2 else
                  motivo_para_nao_apagar_publica(por_id.get(ids[0]), por_id.get(ids[1]), canal))
        if motivo:
            print(f'{par}: NÃO apagado ({motivo})')
            falhou = True
            continue
        nome = f"{ids[0]} '{por_id[ids[0]]['snippet']['title']}' (original {ids[1]} fica)"
        if simular:
            print(f'{nome}: seria apagado')
            continue
        r = requests.delete(f'{youtube.API}/videos', params={'id': ids[0]}, headers={'Authorization': f'Bearer {tk}'},
                            timeout=60)
        print(f'{nome}: ' + ('APAGADO' if r.status_code == 204 else f'falha {r.status_code} {r.text[:300]}'))
        falhou = falhou or r.status_code != 204
    return falhou


def main():
    a = argparse.ArgumentParser()
    a.add_argument('ids', nargs='+')
    a.add_argument('--simular', action='store_true')
    a.add_argument('--publicas', action='store_true', help='cópias já públicas, em pares COPIA=ORIGINAL')
    args = a.parse_args()
    if args.publicas:
        sys.exit(1 if remover_publicas(args.ids, args.simular) else 0)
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
