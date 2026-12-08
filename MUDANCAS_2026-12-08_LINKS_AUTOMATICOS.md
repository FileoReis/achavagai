# 2026-12-08 — Links do Excel clicáveis sem opção manual

## O que mudou
- O AchaVagAI registra automaticamente o protocolo `achavagai://` ao gerar a planilha no Windows.
- O registro fica somente em `HKCU\Software\Classes\achavagai`; não exige administrador.
- O handler é salvo em `%LOCALAPPDATA%\AchaVagAI\abrir_link_chrome.ps1` e atualizado automaticamente a cada exportação.
- As células exibem a URL HTTPS original, mas usam `achavagai://open/...` como destino clicável, para abrir o Chrome sem depender do mapeamento HTTP/HTTPS defeituoso do Windows.
- A opção manual de instalação e o teste manual de protocolo foram removidos do menu `.bat`.
- A Central mantém as opções 1–5 e 0.

## Segurança e fallback
- O protocolo só é registrado se estiver livre ou já pertencer ao AchaVagAI.
- Um protocolo registrado por outro aplicativo não é sobrescrito.
- Se o registro automático falhar ou estiver ocupado, as células usam links HTTPS convencionais e o terminal informa que a abertura depende do navegador padrão do Windows.
- O handler valida o esquema HTTP/HTTPS e usa o Chrome diretamente.

## Validação
- 601 testes automatizados aprovados.
- Testes para registro automático, atualização repetida, prevenção de sobrescrita de protocolo de terceiros e fallback HTTPS.
- A execução real no Windows/Excel do usuário ainda precisa ser confirmada após a atualização.
