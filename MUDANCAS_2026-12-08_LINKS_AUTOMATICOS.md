# Correção dos hyperlinks do Excel — 08/12/2026

- Removido o uso do protocolo personalizado `achavagai://` nos hyperlinks do XLSX. O Excel recusava esse esquema com a mensagem: somente `http`, `https` e `mailto` são permitidos.
- Todas as células de link agora gravam o endereço `http://` ou `https://` real como destino do hyperlink, incluindo links da Jooble.
- O AchaVagAI verifica a associação de `HTTP` e `HTTPS` no perfil atual do Windows.
- Se o Google Chrome não for o padrão, a execução interativa abre `ms-settings:defaultapps` e orienta a selecionar Chrome para HTTP e HTTPS. Em `--sim`, apenas informa o caminho, sem abrir telas.
- Não tenta alterar silenciosamente `UserChoice`: o Windows protege essa preferência e exige confirmação do usuário.
- A Central `.bat` mantém a abertura direta de vagas no Chrome; a abertura da planilha continua usando Excel/LibreOffice/WPS.
- Links de planilhas antigas que tenham destino `achavagai://` precisam ser regenerados; as novas planilhas terão hyperlinks HTTPS nativos.
