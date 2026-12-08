> **Nota: este arquivo registra a implementação anterior do bloqueio; consulte também MUDANCAS_2026-12-08_NETVAGAS_EXCLUIDO.md para a regra atualmente vigente.**

# Correções Windows e bloqueio de destino NetVagas

## Abertura da planilha pelo menu BAT
- A opção 2 deixou de usar `Start-Process` diretamente no `.xlsx`, que dependia da associação de arquivos do Windows.
- O PowerShell procura `EXCEL.EXE` via PATH, registro App Paths e pastas comuns do Office.
- Se o Excel não for encontrado, procura `soffice.exe` do LibreOffice.
- Se nenhum aplicativo compatível estiver instalado, informa o caminho do arquivo sem abrir o Explorador como se a planilha tivesse sido aberta.

## Links HTTPS da planilha
- Os hyperlinks continuam sendo endereços HTTP/HTTPS reais no XLSX. O formato XLSX não consegue definir com segurança o navegador padrão do Windows.
- A opção 1 da Central chama o executável do Chrome diretamente e abre apenas a vaga selecionada.
- A nova opção 5 mostra o diagnóstico das associações HTTP/HTTPS e pode abrir as configurações de Aplicativos padrão do Windows.
- A aba `Como abrir links` explica a diferença entre o hyperlink normal do Excel e a abertura direta pelo Chrome.

## NetVagas via Jooble
- NetVagas permanece fora das fontes diretas e regionais.
- Foi criada uma política central de domínios bloqueados para impedir que links diretos de `netvagas.com.br` entrem na deduplicação e na exportação.
- O coletor Jooble agora verifica links `/away/` antes de incluí-los. Se o redirecionamento apontar para NetVagas, o resultado é descartado.
- Se o destino externo do `/away/` não puder ser verificado, o link também é omitido para não oferecer um caminho que possa levar ao portal pago.
- Destinos externos verificáveis que não estejam bloqueados são mantidos como URL final direta.
- A verificação é limitada aos links de redirecionamento devolvidos pelo portal; não faz login, não resolve CAPTCHA e não tenta contornar bloqueios.

## Testes
- Cobertura para redirecionamento de `/away/` ao NetVagas, redirecionamento JavaScript, destino externo seguro e destino não verificável.
- Cobertura para bloqueio de URLs diretas NetVagas na filtragem e exportação.
- Cobertura para abertura XLSX por executável Excel/LibreOffice e ajuda de protocolos HTTP/HTTPS.

Validação final: 593 testes automatizados aprovados. A abertura real de Excel/Chrome e a configuração HTTP/HTTPS ainda precisam ser confirmadas na máquina Windows do usuário.


## Atualização posterior — links Jooble liberados
- A pedido do usuário, removido o bloqueio que descartava resultados Jooble cujo destino/editor fosse NetVagas.
- O coletor preserva links Jooble `/desc/` e `/away/` como vieram da API, sem tentar resolver o redirecionamento durante a coleta.
- Links diretos NetVagas de outras fontes continuam bloqueados e o NetVagas permanece fora dos coletores ativos.
- A exportação XLSX e o handler `achavagai://` permitem NetVagas somente quando a vaga tem origem `Jooble`.
- Os protocolos aceitos continuam limitados a HTTP/HTTPS; URLs com credenciais embutidas ou esquemas inseguros são rejeitados.
