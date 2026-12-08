# 08/12/2026 — NetVagas excluído inclusive via Jooble

## Correção
- NetVagas volta a ser bloqueado mesmo quando `fonte="Jooble"`.
- Jooble: campos `source` e equivalentes de publisher/origem são inspecionados antes de criar a vaga.
- URL direta NetVagas retornada pela API é descartada.
- Link Jooble `/away/` é resolvido antes de ser oferecido; destino NetVagas é descartado, destino externo seguro é mantido e destino não verificável é removido por segurança.
- `/desc/` com `source=NetVagas` é descartado antes de aparecer no ranking, XLSX, HTML ou Central `.bat`.
- Filtros, Excel, HTML e Central não têm exceções para Jooble.

## Verificação
- Testes de regressão cobrem publisher NetVagas, link direto, redirect HTTP, redirecionamento JavaScript, destino seguro e destino incerto.
- Os testes simulam respostas da API/redirecionadores; não provam que todos os registros reais da Jooble tenham o campo publisher completo.
