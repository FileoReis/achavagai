# Correções adicionais — 2 de dezembro de 2026

## Abertura do XLSX pela Central
- A Central tenta abrir pela automação COM do Excel, pelo executável detectado, LibreOffice, WPS Office e ShellExecute direto.
- Se não houver aplicativo reconhecido, abre o seletor de aplicativos do Windows em vez de passar o arquivo ao Explorer como intermediário.
- Falhas e tentativas são registradas em `AchaVagAI_Central.log`, na pasta da pesquisa.

## Links do Excel no Chrome
- O handler `achavagai://` é registrado diretamente em `HKCU\Software\Classes` via `Microsoft.Win32.RegistryKey`.
- A instalação verifica a leitura de volta das chaves e do comando de abertura.
- Uma associação personalizada de terceiros com o mesmo protocolo não é sobrescrita.
- A opção 7 testa o mecanismo com `https://example.com` e confirma o resultado pelo log local do handler.
- A planilha mantém a URL HTTPS visível/copiável; o destino clicável interno usa `achavagai://`.

## Observação de uso
Depois de instalar ou atualizar pela opção 6, feche e reabra o Excel. Planilhas antigas precisam ser geradas novamente para receber hyperlinks `achavagai://`.
