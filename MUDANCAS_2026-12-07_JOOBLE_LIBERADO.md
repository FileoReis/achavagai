> **Nota: registro histórico. Esta liberação foi revertida em 08/12/2026. NetVagas voltou a ser excluído inclusive de anúncios recebidos pela Jooble.**

# 2026-12-07 — Links da Jooble sem bloqueio de destino NetVagas

## Alteração solicitada
- Removida a regra que descartava resultados da Jooble quando o anunciante/destino era NetVagas.
- Links `/desc/` e `/away/` retornados pela API Jooble são mantidos como vieram da API; a coleta não segue o redirecionamento nem descarta links cujo destino ainda não esteja verificável.
- Itens Jooble cujo campo `source`/`publisher` indica NetVagas também são preservados.
- A filtragem consolidada, o Excel, a Central `.bat` e o protocolo `achavagai://` permitem o destino NetVagas apenas quando a origem da oportunidade é Jooble.

## O que permanece excluído
- NetVagas continua fora da lista de fontes consultadas diretamente.
- URLs diretas de NetVagas provenientes de outros coletores continuam sendo removidas.

## Segurança mantida
- Só são aceitas URLs HTTP/HTTPS com host válido.
- URLs com credenciais embutidas e esquemas como `javascript:`, `file:` e outros não HTTP(S) continuam rejeitadas.
- O usuário deve conferir o domínio de destino antes de se candidatar. Um link da Jooble pode encaminhar para NetVagas, que pode exigir cadastro ou pagamento.

## Testes
- Cobertura de link `/away/` preservado.
- Cobertura de link `/desc/` com `source=NetVagas` preservado.
- Cobertura de URL direta NetVagas retornada pela API Jooble.
- Cobertura de bloqueio de URLs diretas NetVagas vindas de fontes diferentes da Jooble.
- Cobertura de rejeição a esquemas inseguros.

## Atualização do handler já instalado no Windows
- O protocolo `achavagai://` agora identifica a versão do script handler instalado em `%LOCALAPPDATA%\AchaVagAI\abrir_link_chrome.ps1`.
- Se o handler antigo ainda estiver instalado, a Central o reconhece como desatualizado; a opção 6 reinstala/atualiza o script sem sobrescrever protocolos de outros aplicativos.
- Depois de atualizar, feche e reabra o Excel antes de testar hyperlinks.
