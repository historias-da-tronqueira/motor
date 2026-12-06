"""Guarda da mídia de cada episódio entre execuções.

O runner do GitHub começa vazio a cada execução. A voz e as imagens já pagas não podem se perder quando uma
execução falha no meio: elas vão para um release privado do próprio repositório, um por episódio
(tag `midia-EP-0001`), e voltam na retomada. Release de repositório privado é privado, não ocupa a cota de
armazenamento de artefatos e não tem prazo de validade.

Os arquivos são guardados com o caminho achatado: `voz/ato1.wav` vira o asset `voz__ato1.wav`.
"""
import json
import subprocess
from pathlib import Path


TEMP = '.enviando'


def _asset(relativo: str) -> str:
    return relativo.replace('/', '__')


def _relativo(asset: str) -> str:
    return asset.replace('__', '/')


class GuardaRelease:
    """Release do GitHub pela API REST (o `gh release` usa GraphQL, que nem todo ambiente libera)."""
    def __init__(self, episodio: str, repo: str = None):
        import os
        self.tag = f'midia-{episodio}'
        self.episodio = episodio
        from tronqueira.config import repo_dados
        self.repo = repo or repo_dados()

    def _api(self, *args, saida=None, check=True, tentativas=4):
        """gh api com nova tentativa: o envio ao uploads.github.com falha às vezes sem motivo (EP-0005, 15/11/2026)."""
        import time
        for t in range(tentativas):
            r = subprocess.run(['gh', 'api', *args], capture_output=True)
            if r.returncode == 0 or not check:
                break
            if t < tentativas - 1:
                time.sleep(5 * (t + 1))
        if check and r.returncode != 0:
            raise subprocess.CalledProcessError(r.returncode, ['gh', 'api', *args], r.stdout, r.stderr)
        if saida is not None:
            Path(saida).write_bytes(r.stdout)
        return r

    def _release(self):
        """O release do episódio, ou None se ele ainda não existe. Só o 404 quer dizer "não existe": outro erro
        (rede, permissão, limite da API) para a execução, porque tratar como inexistente faria a retomada gerar e
        pagar de novo o que já estava guardado (auditoria S17-14)."""
        r = self._api(f'repos/{self.repo}/releases/tags/{self.tag}', check=False)
        if r.returncode == 0:
            return json.loads(r.stdout)
        erro = (r.stderr or b'') + (r.stdout or b'')
        if b'HTTP 404' in erro or b'Not Found' in erro:
            return None
        raise RuntimeError(f'guarda: não consegui consultar o release {self.tag} (não é 404): '
                           f'{erro.decode(errors="replace")[:200]}')

    def baixar(self, pasta: Path) -> list:
        """Traz tudo o que já foi guardado do episódio. Devolve os caminhos relativos restaurados."""
        rel = self._release()
        if not rel:
            return []
        restaurados = []
        for asset in rel.get('assets', []):
            if asset['name'].endswith(TEMP):          # sobra de uma troca interrompida: não é mídia válida
                continue
            destino = pasta / _relativo(asset['name'])
            destino.parent.mkdir(parents=True, exist_ok=True)
            self._api('-H', 'Accept: application/octet-stream', f"repos/{self.repo}/releases/assets/{asset['id']}",
                      saida=destino)
            restaurados.append(_relativo(asset['name']))
        return sorted(restaurados)

    def guardar(self, pasta: Path, relativos: list):
        """Envia os arquivos, substituindo os de mesmo nome."""
        relativos = [r for r in relativos if (pasta / r).exists()]
        if not relativos:
            return
        rel = self._release()
        if not rel:
            r = self._api('-X', 'POST', f'repos/{self.repo}/releases', '-f', f'tag_name={self.tag}',
                          '-f', f'name=Mídia de {self.episodio}', '-F', 'prerelease=true', '-f', 'make_latest=false',
                          '-f', 'body=Mídia já paga do episódio (voz, imagens, vídeo). Gerado pela produção.')
            rel = json.loads(r.stdout)
        existentes = {a['name']: a['id'] for a in rel.get('assets', [])}
        for r in relativos:
            nome = _asset(r)
            # Troca segura (auditoria S17-15): sobe com nome temporário, só então apaga o antigo e renomeia.
            # Uma falha no meio deixa a versão anterior intacta.
            if nome + TEMP in existentes:
                self._api('-X', 'DELETE', f'repos/{self.repo}/releases/assets/{existentes[nome + TEMP]}')
            novo = json.loads(self._api(
                '-X', 'POST', '-H', 'Content-Type: application/octet-stream',
                f"https://uploads.github.com/repos/{self.repo}/releases/{rel['id']}/assets?name={nome}{TEMP}",
                '--input', str(pasta / r)).stdout)
            if novo.get('size') != (pasta / r).stat().st_size:
                raise RuntimeError(f'guarda: envio de {nome} chegou com tamanho {novo.get("size")}; a versão anterior foi mantida')
            if nome in existentes:
                self._api('-X', 'DELETE', f'repos/{self.repo}/releases/assets/{existentes[nome]}')
            self._api('-X', 'PATCH', f"repos/{self.repo}/releases/assets/{novo['id']}", '-f', f'name={nome}')


    def apagar(self, relativos: list):
        """Tira arquivos da guarda (imagem reprovada na conferência humana, por exemplo)."""
        rel = self._release()
        if not rel:
            return
        alvo = {_asset(r) for r in relativos}
        for a in rel.get('assets', []):
            if a['name'] in alvo:
                self._api('-X', 'DELETE', f"repos/{self.repo}/releases/assets/{a['id']}")


class GuardaLocal:
    """Para testes e para rodar fora do GitHub: uma pasta faz o papel do release."""
    def __init__(self, episodio: str, raiz: Path):
        self.dir = Path(raiz) / f'midia-{episodio}'

    def baixar(self, pasta: Path) -> list:
        if not self.dir.exists():
            return []
        out = []
        for f in self.dir.iterdir():
            destino = pasta / _relativo(f.name)
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(f.read_bytes())
            out.append(_relativo(f.name))
        return sorted(out)

    def guardar(self, pasta: Path, relativos: list):
        self.dir.mkdir(parents=True, exist_ok=True)
        for r in relativos:
            if (pasta / r).exists():
                (self.dir / _asset(r)).write_bytes((pasta / r).read_bytes())

    def apagar(self, relativos: list):
        for r in relativos:
            (self.dir / _asset(r)).unlink(missing_ok=True)
