"""Põe as datas do calendário aprovado no PUBLICAR.md dos episódios prontos e acrescenta à descrição o rótulo
editorial (registro, lenda ou ficção) quando ainda não estiver lá. Baixa da guarda só metadados e cortes.

    datar_publicacao.py docs/calendario_lancamento.json

O JSON é uma lista de {"episodio": "EP-0001", "data": "2026-11-20", "categoria": "Itã documentado", "linha": "Itãs e voduns"}."""
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import embalagem, publicacao  # noqa: E402
from tronqueira.guarda import GuardaRelease  # noqa: E402

PRECISA = {'metadados.json': 'metadados.json', 'cortes__cortes.json': 'cortes/cortes.json'}


def com_rotulo(desc: str, categoria: str | None) -> str:
    r = embalagem.rotulo(categoria)
    if not r or r in desc:
        return desc
    if '\n\nCapítulos' in desc:
        return desc.replace('\n\nCapítulos', f'\n\n{r}\n\nCapítulos', 1)
    partes = desc.split('\n\n')
    return '\n\n'.join(partes[:2] + [r] + partes[2:])


def datar(ep: str, data: str, categoria: str | None, linha: str | None = None, alternativos: list | None = None):
    g = GuardaRelease(ep)
    rel = g._release()
    if not rel:
        raise SystemExit(f'{ep}: sem guarda')
    p = Path(tempfile.mkdtemp())
    for a in rel.get('assets', []):
        if a['name'] in PRECISA:
            destino = p / PRECISA[a['name']]
            destino.parent.mkdir(parents=True, exist_ok=True)
            g._api('-H', 'Accept: application/octet-stream', f"repos/{g.repo}/releases/assets/{a['id']}", saida=destino)
    meta = json.loads((p / 'metadados.json').read_text(encoding='utf-8'))
    meta['descricao'] = com_rotulo(meta['descricao'], categoria)
    if linha:
        meta['linha'] = linha
    if alternativos:   # títulos do teste A/B trocados por decisão editorial (ex.: variante "História de X")
        meta['titulos_alternativos'] = alternativos
    (p / 'metadados.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    (p / 'descricao.txt').write_text(meta['descricao'], encoding='utf-8')
    publicacao.pacote(p, datetime.strptime(data, '%Y-%m-%d'))
    g.guardar(p, ['metadados.json', 'descricao.txt', 'PUBLICAR.md'])
    print(ep, data, 'datado;', embalagem.rotulo(categoria) or 'sem rótulo')


if __name__ == '__main__':
    for item in json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')):
        datar(item['episodio'], item['data'], item.get('categoria'), item.get('linha'), item.get('titulos_alternativos'))
