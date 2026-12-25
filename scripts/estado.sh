#!/usr/bin/env bash
# Estado do sistema entre execuções do GitHub Actions: o banco SQLite (episódios, livro-caixa, publicações, métricas)
# mora na branch `estado` do próprio repositório.
#   scripts/estado.sh baixar <arquivo.db>   traz o banco da branch (se ainda não existir, não faz nada)
#   scripts/estado.sh gravar <arquivo.db>   grava o banco na branch, com um commit por execução
# Os workflows que usam o estado ficam no mesmo grupo de concorrência ("estado"), então nunca há duas gravações
# ao mesmo tempo. A gravação roda mesmo se a execução falhar, para o livro-caixa nunca perder um gasto.
set -euo pipefail
acao="$1"
ramo="${ESTADO_BRANCH:-estado}"
banco="$(realpath -m "$2")"
aqui="$(realpath "$0")"
tentativa="${ESTADO_TENTATIVA:-1}"
# ESTADO_GIT: clone do repositório dos dados quando o motor roda em outro repositório (o público). Vazio: o próprio.
raiz="${ESTADO_GIT:-$(git rev-parse --show-toplevel)}"
cd "$raiz"

case "$acao" in
  baixar)
    mkdir -p "$(dirname "$banco")"
    # Só começa do zero se a branch NÃO existe no remoto. Falha de rede ou de acesso com a branch existente encerra
    # com erro: um banco vazio gravado depois apagaria o livro-caixa e os episódios (auditoria de 04/12, S17-07).
    if git ls-remote --exit-code --heads origin "$ramo" >/dev/null 2>&1; then
      git fetch -q --depth 1 origin "$ramo" || { echo "estado: a branch existe, mas o fetch falhou; parando" >&2; exit 1; }
      git show FETCH_HEAD:tronqueira.db > "$banco"
      python3 -c "import sqlite3,sys; r=sqlite3.connect(sys.argv[1]).execute('PRAGMA integrity_check').fetchone()[0]; sys.exit(r!='ok')" "$banco" \
        || { echo "estado: banco baixado não passou no integrity_check; parando" >&2; exit 1; }
      cp "$banco" "$banco.lido"                    # cópia intocada: sem ela não dá para saber o que esta execução mudou
      git rev-parse FETCH_HEAD > "$banco.base"     # o que foi lido, para o gravar conferir (auditoria S17-08)
      echo "estado: banco baixado ($(stat -c %s "$banco") bytes)"
    else
      codigo=$?
      if [ "$codigo" -eq 2 ]; then
        echo "estado: branch ainda não existe; começa com banco novo"
        : > "$banco.base"
      else
        echo "estado: não consegui consultar o remoto (código $codigo); parando" >&2; exit 1
      fi
    fi
    ;;
  gravar)
    # Commit feito por "encanamento" do git (sem checkout nem worktree): o blob do banco vira a única entrada da
    # árvore, com o commit anterior da branch como pai.
    [ -f "$banco" ] || { echo "estado: nada para gravar"; exit 0; }
    blob="$(git hash-object -w "$banco")"
    arvore="$(printf '100644 blob %s\ttronqueira.db\n' "$blob" | git mktree)"
    pai=()
    base="$(cat "$banco.base" 2>/dev/null || echo SEM_BASE)"
    if git fetch -q --depth 1 origin "$ramo" 2>/dev/null; then
      if [ "$(git rev-parse FETCH_HEAD^{tree})" = "$arvore" ]; then echo "estado: sem mudança"; exit 0; fi
      atual="$(git rev-parse FETCH_HEAD)"
      # Comparar e trocar (auditoria S17-08): se outro escritor gravou depois da nossa leitura, gravar por cima
      # apagaria o que ele registrou. Junta as mudanças desta execução às dele (fundir_estado.py) e tenta de novo; se
      # os dois mexeram na mesma linha, para, com o banco local preservado no runner e no artifact.
      if [ "$base" != "$atual" ]; then
        if [ -f "$banco.lido" ] && [ "$tentativa" -le 3 ]; then
          git show FETCH_HEAD:tronqueira.db > "$banco.remoto"
          cp "$banco.remoto" "$banco.novo_lido"
          if python3 "$(dirname "$aqui")/fundir_estado.py" "$banco.lido" "$banco" "$banco.remoto"; then
            mv "$banco.novo_lido" "$banco.lido"; echo "$atual" > "$banco.base"; rm -f "$banco.remoto"
            ESTADO_TENTATIVA=$((tentativa + 1)) exec bash "$aqui" gravar "$banco"
          fi
          rm -f "$banco.remoto" "$banco.novo_lido"
        fi
        echo "estado: a branch mudou desde a leitura (lido ${base:-nada}, agora $atual); não gravo por cima" >&2
        exit 1
      fi
      pai=(-p "$atual")
    elif [ -n "$base" ] && [ "$base" != "SEM_BASE" ]; then
      echo "estado: não consegui ler a branch para conferir antes de gravar; parando" >&2; exit 1
    fi
    commit="$(GIT_AUTHOR_NAME=tronqueira-bot GIT_AUTHOR_EMAIL=tronqueira-bot@users.noreply.github.com \
              GIT_COMMITTER_NAME=tronqueira-bot GIT_COMMITTER_EMAIL=tronqueira-bot@users.noreply.github.com \
              git commit-tree "$arvore" "${pai[@]}" -m "estado: ${GITHUB_WORKFLOW:-local} ${GITHUB_RUN_ID:-}")"
    if ! git push -q origin "$commit:refs/heads/$ramo"; then       # outro gravou entre a conferência e o push
      [ "$tentativa" -le 3 ] || exit 1
      sleep 3; ESTADO_TENTATIVA=$((tentativa + 1)) exec bash "$aqui" gravar "$banco"
    fi
    echo "estado: banco gravado ($commit)"
    ;;
  *)
    echo "uso: $0 baixar|gravar <arquivo.db>" >&2
    exit 2
    ;;
esac
