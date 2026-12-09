# GROWTH-01.1 — Base experimental (modo sombra)

Escopo: preparar ingestão offline e auditável de métricas de vídeos curtos; sem alterar agenda, produção, pagamentos ou regras de seleção. Dados reais ficam exclusivamente no repositório privado. Nenhuma API externa é chamada por estes módulos.

## Como validar
`python -m pytest -q tests/test_growth.py tests/test_aprendizado.py`

`python scripts/importar_growth.py --arquivo <lote.json>` (somente leitura).
Para gravar em banco **local de quarentena**, informar `--aplicar --banco <quarentena.db>`.
Não importar no banco de produção nem rodar workflow de importação sem revisão. O lote é imutável por ID; revisões usam outro lote_id. Nenhuma junção automática por título, nenhuma identidade de Meta API inferida a partir de shortcode.

## Contrato schema 1
Fonte muse/metricool/meta; lote_id estável; tipo snapshot_descritivo ou snapshot_datado; data_referencia (referência declarada, não prova de coleta); coletado_em ISO com offset ou null; registros Instagram com registro_id (identidade **local da linha**, não ID de post), shortcode e permalink (ambos null se não conciliados), publicado_em ISO com offset ou null, publicado_em_reportado opcional e metricas. Shortcode não equivale a ID numérico da API. Campos numéricos e unidades explícitas: views, viewers, alcance (não equivalentes), curtidas, comentarios, salvamentos, compartilhamentos, seguidores_atribuidos, duracao_s, tempo_medio_s, skip_3s_pct, nao_seguidores_pct, origem_reels_pct. Ausente ou null não é zero. Proporção assistida = tempo médio/duração, não conclusão; pode exceder 100% com repetição.

Fotografia descritiva nunca participa de D+1/D+7. Para snapshot_datado, exige identificador do Reel e instantes confirmados de publicação e coleta com offset; janela por dia civil de Brasília, não 24/168 horas exatas. Fontes e capturas não misturadas automaticamente. O resumo apresenta n por métrica e soma observada, não total deduplicado da conta.

O coletor legado permanece compatível; novos campos em CAMPOS_REDES são preservados quando fornecidos com as unidades acima. Para análise prospectiva usar dataset_redes(..., tolerancia_dias=0), sem aproximar snapshots ausentes. Consumidores legados não são alterados. Não alimentar bandido/ML com lote retrospectivo.

## Aceite
- Cobertura e ausência/zero explícitos; validação de identidade, duplicatas, unidades e fuso.
- Importação idempotente, isolada e sem chamadas pagas.
- Compatibilidade com coleta existente e seleção estrita opcional.
- CI/revisão independente necessárias. Próximo incremento: reconciliar IDs com cortes/releases, classificar ganchos reais cegamente e só então planejar microarcos. Não ativar produção, mudar cadência ou fazer merge automático.
