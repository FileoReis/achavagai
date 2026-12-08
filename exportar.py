"""Exporta oportunidades para Excel e cria uma Central de Resultados (.BAT/.PS1).

As células exibem a URL HTTPS original e recebem hyperlinks clicáveis. No Windows,
o protocolo local AchaVagAI é registrado automaticamente para abrir os links no
Chrome sem depender da associação HTTP/HTTPS defeituosa do sistema.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from classificacao import classificar_vaga
from filtros import idade_em_dias
from matcher import MOTIVO_SEM_IA
from politica_links import dominio_bloqueado

LIMITE_CELULA = 32000
LIMITE_LINK = 2000

# Fora do Windows, os testes mantêm o protocolo especial para validar o workbook.
# No Windows, o estado é definido automaticamente em salvar_excel(), antes de
# gravar o XLSX. Se o registro local falhar, o fallback é um hyperlink HTTPS normal.
_PROTOCOLO_WINDOWS_ATIVO = sys.platform != "win32"
_STATUS_PROTOCOLO_WINDOWS: tuple[bool, str] | None = None


def selecionar_vagas_aba_principal(ranking: list[tuple]) -> list[tuple]:
    """Retorna exatamente as linhas da aba principal ``Vagas`` do Excel.

    A aba principal contém somente oportunidades cuja data de publicação pôde
    ser interpretada. Anúncios sem data ficam exclusivamente na aba própria.
    Este helper é compartilhado pelo Excel e pelo painel HTML para impedir que
    os dois relatórios apresentem universos diferentes.
    """
    return [
        item for item in ranking
        if idade_em_dias(getattr(item[0], "data_publicacao", "")) is not None
    ]

_VERDE = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
_AMARELO = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
_VERMELHO = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
_AZUL_CLARO = PatternFill(start_color="DDEBF7", end_color="DDEBF7", fill_type="solid")

_COLUNAS = [
    "Pontuação (%)", "Nova", "Cargo / Título", "Empresa", "Cidade",
    "Publicada em", "Fonte", "Motivo (IA)", "Link", "Classificação",
    "Data confirmada?", "Base da pontuação", "Situação da nota",
]


def limpar_celula(valor) -> str:
    texto = "" if valor is None else str(valor)
    return ILLEGAL_CHARACTERS_RE.sub("", texto)[:LIMITE_CELULA]


def _texto_seguro_excel(valor) -> str:
    """Neutraliza texto externo que poderia ser interpretado como fórmula."""
    texto = limpar_celula(valor)
    if texto.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + texto
    return texto


def _url_http_valida(valor: str, permitir_netvagas: bool = False) -> str | None:
    texto = limpar_celula(valor).strip()
    if not texto or len(texto) > LIMITE_LINK or any(ord(ch) < 32 for ch in texto):
        return None
    try:
        partes = urlsplit(texto)
    except ValueError:
        return None
    if partes.scheme.lower() not in {"http", "https"} or not partes.netloc:
        return None
    if partes.username or partes.password:
        return None
    if dominio_bloqueado(texto) and not permitir_netvagas:
        return None
    return texto


def _link_protocolo_achavagai(url: str, permitir_netvagas: bool = False) -> str:
    """Gera o alvo local usado pelo hyperlink clicável no Excel.

    No Windows, o protocolo local é registrado automaticamente na geração da
    planilha. Fora do Windows, é usado apenas nos testes do workbook.
    """
    url_valida = _url_http_valida(url, permitir_netvagas=permitir_netvagas)
    if not url_valida:
        return ""
    token = base64.urlsafe_b64encode(url_valida.encode("utf-8")).decode("ascii").rstrip("=")
    return f"achavagai://open/{token}"


def _formatar_cabecalho(ws, n_colunas: int) -> None:
    fonte = Font(bold=True, color="FFFFFF")
    fundo = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")
    for coluna in range(1, n_colunas + 1):
        celula = ws.cell(row=1, column=coluna)
        celula.font = fonte
        celula.fill = fundo
        celula.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30


def _colocar_link(celula, link: str, permitir_netvagas: bool = False) -> None:
    url = _url_http_valida(link, permitir_netvagas=permitir_netvagas)
    if url:
        celula.value = url  # mantém a URL HTTPS visível e copiável
        if sys.platform == "win32" and not _PROTOCOLO_WINDOWS_ATIVO:
            # Fallback padrão: continua sendo um hyperlink HTTPS real do Excel.
            alvo = url
        else:
            # No Windows, o protocolo local é registrado automaticamente ao gerar
            # a planilha; isso contorna a associação HTTP/HTTPS quebrada do usuário.
            alvo = _link_protocolo_achavagai(url, permitir_netvagas=permitir_netvagas)
        celula.hyperlink = alvo
        celula.font = Font(color="0563C1", underline="single")
        celula.alignment = Alignment(wrap_text=True, vertical="top")
    else:
        celula.value = _texto_seguro_excel(link)


def _linha_vaga(
    item: tuple, novas: set[int], termos_busca, perfil, nota_minima: float | None = None
) -> tuple[list, str, bool, str | None]:
    vaga, pontuacao, motivo = item
    categoria = classificar_vaga(vaga, termos_busca, perfil)
    idade = idade_em_dias(getattr(vaga, "data_publicacao", ""))
    data_confirmada = idade is not None
    avaliacao_local = motivo == MOTIVO_SEM_IA
    if avaliacao_local:
        # Mantém a coluna "Motivo (IA)" vazia; a coluna "Base da pontuação"
        # informa explicitamente que essa linha recebeu apenas similaridade local.
        motivo_exibido = ""
        base_pontuacao = "Similaridade textual local (TF-IDF)"
        situacao_nota = "Não comparável à nota mínima da IA"
    else:
        motivo_exibido = motivo
        base_pontuacao = "IA ou cache de avaliação anterior"
        if nota_minima is None:
            situacao_nota = "Sem corte por nota mínima"
        elif float(pontuacao) >= float(nota_minima):
            situacao_nota = "Atingiu a nota mínima"
        else:
            situacao_nota = "Abaixo da nota mínima"
    valores = [
        round(float(pontuacao), 1),
        "sim" if id(vaga) in novas else "",
        _texto_seguro_excel(getattr(vaga, "titulo", "")),
        _texto_seguro_excel(getattr(vaga, "empresa", "")),
        _texto_seguro_excel(getattr(vaga, "cidade", "")),
        _texto_seguro_excel(getattr(vaga, "data_publicacao", "")),
        _texto_seguro_excel(getattr(vaga, "fonte", "")),
        _texto_seguro_excel(motivo_exibido),
        "",  # o hyperlink é aplicado abaixo
        categoria,
        "Sim" if data_confirmada else "Não confirmada",
        base_pontuacao,
        situacao_nota,
    ]
    return valores, categoria, data_confirmada, getattr(vaga, "link", "")


def _preencher_aba(
    wb: Workbook, nome: str, itens: list[tuple], novas: set[int], termos_busca, perfil,
    incluir_categoria: bool = True, nota_minima: float | None = None,
) -> None:
    ws = wb.create_sheet(nome)
    colunas = list(_COLUNAS if incluir_categoria else _COLUNAS[:9])
    ws.append(colunas)
    _formatar_cabecalho(ws, len(colunas))
    for item in itens:
        valores, categoria, data_confirmada, link = _linha_vaga(
            item, novas, termos_busca, perfil, nota_minima
        )
        ws.append(valores if incluir_categoria else valores[:9])
        linha = ws.max_row
        _colocar_link(ws.cell(row=linha, column=9), link, permitir_netvagas=str(getattr(item[0], "fonte", "")).casefold() == "jooble")
        nota = ws.cell(row=linha, column=1)
        nota.alignment = Alignment(horizontal="center", vertical="center")
        nota.fill = _VERDE if item[1] >= 80 else (_AMARELO if item[1] >= 50 else _VERMELHO)
        ws.cell(row=linha, column=2).alignment = Alignment(horizontal="center")
        ws.cell(row=linha, column=8).alignment = Alignment(wrap_text=True, vertical="top")
        if incluir_categoria:
            ws.cell(row=linha, column=10).fill = _AZUL_CLARO
            ws.cell(row=linha, column=11).alignment = Alignment(horizontal="center")
        ws.row_dimensions[linha].height = 42

    larguras = {
        1: 14, 2: 8, 3: 50, 4: 26, 5: 22, 6: 21, 7: 18, 8: 60, 9: 62,
        10: 25, 11: 18, 12: 34, 13: 30,
    }
    for indice, largura in larguras.items():
        if indice <= len(colunas):
            ws.column_dimensions[get_column_letter(indice)].width = largura
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(colunas))}{max(ws.max_row, 1)}"


def _aba_ajuda(wb: Workbook) -> None:
    ws = wb.create_sheet("Como abrir links")
    linhas = [
        ["Como abrir os links das vagas"],
        ["Os links da coluna Link são clicáveis. No Windows, o AchaVagAI configura automaticamente um protocolo local para encaminhá-los ao Google Chrome, sem exigir que você escolha uma opção de instalação no menu."],
        ["A configuração é feita automaticamente ao gerar a planilha, somente para seu usuário do Windows (HKCU), sem exigir administrador. Depois disso, basta clicar no link dentro do Excel."],
        ["Se o registro automático não puder ser feito, a célula recebe um hyperlink HTTPS convencional. Nesse caso, a abertura depende do navegador padrão configurado no Windows."],
        ["Na Central: 1 abre uma vaga pelo número; 2 abre esta planilha; 3 abre o painel/plataforma; 4 abre a pasta; 5 mostra esta ajuda; 0 sai."],
        ["O texto visível na coluna Link é a URL HTTPS original e pode ser copiado. O clique usa o protocolo local AchaVagAI, registrado automaticamente durante a geração do arquivo, para abrir no Chrome. Links da Jooble podem encaminhar a portais externos, inclusive NetVagas."],
        ["Nas abas, 'Base da pontuação' identifica notas da IA/cache ou similaridade TF-IDF local. Notas TF-IDF não são comparáveis às notas da IA."],
        ["'Todas as vagas' reúne o universo que passou pelos filtros obrigatórios. Vagas não avaliadas pela IA aparecem com pontuação local e essa condição fica explícita."],
        ["'Situação da nota' informa se uma nota da IA atingiu o corte mínimo. A similaridade TF-IDF não é aprovada/reprovada por esse corte."],
        ["A busca direta no NetVagas continua desativada. Por solicitação do usuário, links retornados pela Jooble são preservados e podem redirecionar para portais externos, inclusive NetVagas. Confira o destino antes de se candidatar."],
        ["Atenção: nunca informe senhas ou dados bancários em páginas desconhecidas."],
    ]
    for row in linhas:
        ws.append(row)
    ws.merge_cells("A1:F1")
    ws["A1"].font = Font(bold=True, size=15, color="FFFFFF")
    ws["A1"].fill = PatternFill(start_color="2F5597", end_color="2F5597", fill_type="solid")
    ws["A1"].alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 28
    for row in range(2, len(linhas) + 1):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        ws.cell(row, 1).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 42
    ws.column_dimensions["A"].width = 34
    for col in "BCDEF":
        ws.column_dimensions[col].width = 18
    ws.freeze_panes = "A2"


_HANDLER_PROTOCOLO_PS1 = r'''# AchaVagAI link handler version: jooble-external-destinations-enabled-2026-12-07
param([Parameter(Position=0)][string]$Uri)
$ErrorActionPreference = 'Stop'
$logDir = Join-Path $env:LOCALAPPDATA 'AchaVagAI'
$logPath = Join-Path $logDir 'abrir_links.log'
function Write-HandlerLog([string]$Mensagem) {
    try {
        New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        Add-Content -LiteralPath $logPath -Value ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Mensagem) -Encoding UTF8
    } catch { }
}
try {
    if ([string]::IsNullOrWhiteSpace($Uri)) { throw 'O link recebido está vazio.' }
    $protocolo = [Uri]$Uri
    if ($protocolo.Scheme -ne 'achavagai' -or $protocolo.Host -ne 'open') { throw 'Protocolo AchaVagAI inválido.' }
    $token = $protocolo.AbsolutePath.Trim('/')
    if ([string]::IsNullOrWhiteSpace($token) -or $token -notmatch '^[A-Za-z0-9_-]+$') { throw 'Código do link inválido.' }
    $base64 = $token.Replace('-', '+').Replace('_', '/')
    while (($base64.Length % 4) -ne 0) { $base64 += '=' }
    $urlTexto = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($base64))
    if ($urlTexto.Contains('"') -or [regex]::IsMatch($urlTexto, '[\x00-\x1F]')) { throw 'O endereço contém caracteres inválidos.' }
    $destino = [Uri]$urlTexto
    if ($destino.Scheme -notin @('http', 'https') -or -not $destino.Host) { throw 'Somente links HTTP/HTTPS são permitidos.' }
    $hostDestino = $destino.IdnHost.ToLowerInvariant()
    $chrome = $null
    $comando = Get-Command 'chrome.exe' -ErrorAction SilentlyContinue
    if ($comando -and $comando.Source -and (Test-Path -LiteralPath $comando.Source)) { $chrome = $comando.Source }
    if (-not $chrome) {
        $raizes = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) | Where-Object { $_ }
        foreach ($raiz in $raizes) {
            $candidato = Join-Path $raiz 'Google\Chrome\Application\chrome.exe'
            if (Test-Path -LiteralPath $candidato) { $chrome = $candidato; break }
        }
    }
    if (-not $chrome) { throw 'Google Chrome não encontrado. Instale o Chrome ou use a Central de Resultados.' }
    Start-Process -FilePath $chrome -ArgumentList ('--new-tab "{0}"' -f $urlTexto) -ErrorAction Stop | Out-Null
    Write-HandlerLog ('OK host={0}' -f $hostDestino)
} catch {
    Write-HandlerLog ('ERRO {0}' -f $_.Exception.Message)
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, 'AchaVagAI - abrir link', 'OK', 'Warning') | Out-Null
    } catch { }
    exit 1
}
'''


def _registrar_protocolo_windows() -> tuple[bool, str]:
    """Registra automaticamente achavagai:// no HKCU, sem privilégios admin.

    O handler fica na pasta AchaVagAI dentro de LOCALAPPDATA. Não altera as associações
    globais HTTP/HTTPS do Windows. Se o protocolo já pertencer a outro aplicativo,
    não o sobrescreve; nesse caso o XLSX recebe hyperlinks HTTPS convencionais.
    """
    if sys.platform != "win32":
        return True, "Registro de protocolo não necessário nesta plataforma."

    try:
        import winreg  # type: ignore[import-not-found]
    except Exception as erro:
        return False, f"Módulo winreg indisponível: {type(erro).__name__}"

    local_app_data = os.environ.get("LOCALAPPDATA")
    windir = os.environ.get("WINDIR", r"C:\Windows")
    if not local_app_data:
        return False, "LOCALAPPDATA não está definido no Windows."

    diretorio = Path(local_app_data) / "AchaVagAI"
    handler_path = diretorio / "abrir_link_chrome.ps1"
    powershell_exe = Path(windir) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not powershell_exe.is_file():
        return False, "Windows PowerShell 5.1 não foi localizado."

    base_path = r"Software\Classes\achavagai"
    command_path = base_path + r"\shell\open\command"
    expected_command_fragment = str(handler_path)
    key_base = None
    key_command = None
    try:
        # Só atualiza um registro já pertencente ao AchaVagAI. Nunca toma o lugar
        # de outro aplicativo que eventualmente tenha registrado o mesmo esquema.
        marcador_atual = ""
        comando_atual = ""
        base_existe = False
        comando_existe = False
        try:
            key_base = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base_path, 0, winreg.KEY_READ)
            base_existe = True
            try:
                marcador_atual = str(winreg.QueryValueEx(key_base, "")[0] or "")
            except OSError:
                marcador_atual = ""
            try:
                comando_atual = str(winreg.QueryValueEx(key_base, "URL Protocol")[0] or "")
            except OSError:
                comando_atual = ""
        except FileNotFoundError:
            key_base = None
        finally:
            if key_base is not None:
                winreg.CloseKey(key_base)
                key_base = None

        try:
            key_command = winreg.OpenKey(winreg.HKEY_CURRENT_USER, command_path, 0, winreg.KEY_READ)
            comando_existe = True
            try:
                comando_atual = str(winreg.QueryValueEx(key_command, "")[0] or "")
            except OSError:
                comando_atual = ""
        except FileNotFoundError:
            key_command = None
        finally:
            if key_command is not None:
                winreg.CloseKey(key_command)
                key_command = None

        registro_ja_nosso = (
            "AchaVagAI" in marcador_atual
            or "\\AchaVagAI\\abrir_link_chrome.ps1".casefold() in comando_atual.casefold()
        )
        registro_existente = base_existe or comando_existe
        if registro_existente and not registro_ja_nosso:
            return False, "O protocolo achavagai já pertence a outro aplicativo; não foi alterado."

        diretorio.mkdir(parents=True, exist_ok=True)
        handler_path.write_text(_HANDLER_PROTOCOLO_PS1, encoding="utf-8-sig")

        comando = (
            f'"{powershell_exe}" -NoLogo -NoProfile -WindowStyle Hidden '
            f'-ExecutionPolicy Bypass -File "{handler_path}" "%1"'
        )
        key_base = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, base_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ
        )
        winreg.SetValueEx(
            key_base, "", 0, winreg.REG_SZ,
            "URL:AchaVagAI - abrir vagas no Google Chrome",
        )
        winreg.SetValueEx(key_base, "URL Protocol", 0, winreg.REG_SZ, "")
        winreg.CloseKey(key_base)
        key_base = None

        key_command = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, command_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ
        )
        winreg.SetValueEx(key_command, "", 0, winreg.REG_SZ, comando)
        winreg.CloseKey(key_command)
        key_command = None

        # Confere os valores efetivamente gravados, antes de dizer que está ativo.
        key_command = winreg.OpenKey(winreg.HKEY_CURRENT_USER, command_path, 0, winreg.KEY_READ)
        comando_verificado = str(winreg.QueryValueEx(key_command, "")[0])
        winreg.CloseKey(key_command)
        key_command = None
        if expected_command_fragment.casefold() not in comando_verificado.casefold() or '"%1"' not in comando_verificado:
            return False, "O Windows não confirmou o registro completo do protocolo."

        log_dir = diretorio
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "registro_protocolo.log").open("a", encoding="utf-8") as log:
            from datetime import datetime
            log.write(f"{datetime.now().isoformat(timespec='seconds')} Protocolo AchaVagAI registrado/atualizado automaticamente.\n")
        return True, "Links do Excel configurados automaticamente para abrir no Chrome."
    except Exception as erro:
        return False, f"Falha ao registrar protocolo: {type(erro).__name__}: {erro}"
    finally:
        if key_command is not None:
            try:
                winreg.CloseKey(key_command)
            except Exception:
                pass
        if key_base is not None:
            try:
                winreg.CloseKey(key_base)
            except Exception:
                pass


def obter_status_protocolo_windows() -> tuple[bool, str] | None:
    """Devolve o resultado do registro automático feito na última exportação."""
    return _STATUS_PROTOCOLO_WINDOWS


def _gerar_atalho_chrome(caminho_xlsx: Path, ranking: list[tuple]) -> tuple[Path, Path]:
    """Cria a Central para abrir vaga individual, XLSX, HTML ou pasta da pesquisa."""
    links = []
    vistos = set()
    for vaga, _nota, _motivo in ranking:
        eh_jooble = str(getattr(vaga, "fonte", "")).casefold() == "jooble"
        url = _url_http_valida(getattr(vaga, "link", ""), permitir_netvagas=eh_jooble)
        if url and url not in vistos:
            links.append({"titulo": limpar_celula(getattr(vaga, "titulo", "Vaga"))[:120], "url": url})
            vistos.add(url)
    # Mesmo sem links externos, o menu continua útil para abrir a planilha,
    # o painel HTML ou a pasta da pesquisa. A opção de vaga individual será
    # apresentada como indisponível quando a lista estiver vazia.
    nome_base = f"abrir_links_chrome_{caminho_xlsx.stem}"
    caminho_bat = caminho_xlsx.with_name(nome_base + ".bat")
    caminho_ps1 = caminho_xlsx.with_name(nome_base + ".ps1")
    caminho_html = caminho_xlsx.with_suffix(".html")

    # JSON Lines evita ambiguidades do ConvertFrom-Json com arrays na raiz em
    # diferentes versões do PowerShell. Cada item continua sendo um registro escalar.
    payload_texto = "\n".join(
        json.dumps(item, ensure_ascii=False, separators=(",", ":"))
        for item in links
    )
    payload = base64.b64encode(payload_texto.encode("utf-8")).decode("ascii")
    html_nome_b64 = base64.b64encode(caminho_html.name.encode("utf-8")).decode("ascii")
    xlsx_nome_b64 = base64.b64encode(caminho_xlsx.name.encode("utf-8")).decode("ascii")
    data_nome_b64 = base64.b64encode(caminho_xlsx.with_suffix(".json").name.encode("utf-8")).decode("ascii")
    app_script_b64 = base64.b64encode(str(Path(__file__).with_name("painel_local.py").resolve()).encode("utf-8")).decode("ascii")

    ps1 = r"""$ErrorActionPreference = 'Stop'
$encoded = '__PAYLOAD__'
$htmlNameEncoded = '__HTML_NAME__'
$xlsxNameEncoded = '__XLSX_NAME__'
$dataNameEncoded = '__DATA_NAME__'
$appScriptEncoded = '__APP_SCRIPT__'
$raw = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($encoded))
$htmlName = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($htmlNameEncoded))
$xlsxName = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($xlsxNameEncoded))
$dataName = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($dataNameEncoded))
$appScript = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($appScriptEncoded))
$painelHtml = Join-Path $PSScriptRoot $htmlName
$planilhaXlsx = Join-Path $PSScriptRoot $xlsxName
$dadosPainel = Join-Path $PSScriptRoot $dataName
$bancoCarreira = Join-Path $PSScriptRoot 'carreira.sqlite3'

# Cada linha contém exatamente um objeto JSON: uma escolha abre uma única vaga.
$links = [System.Collections.Generic.List[object]]::new()
foreach ($linha in ($raw -split "`r?`n")) {
    if ([System.String]::IsNullOrWhiteSpace($linha)) { continue }
    $item = ConvertFrom-Json -InputObject $linha -ErrorAction Stop
    if ($null -eq $item -or $item.titulo -is [array] -or $item.url -is [array]) {
        Write-Host 'Um registro de link possui formato invalido e foi ignorado.' -ForegroundColor Yellow
        continue
    }
    $titulo = [string]$item.titulo
    $url = [string]$item.url
    if ([System.String]::IsNullOrWhiteSpace($titulo) -or $url -notmatch '^https?://') {
        Write-Host 'Um registro sem titulo ou com URL invalida foi ignorado.' -ForegroundColor Yellow
        continue
    }
    [void]$links.Add([pscustomobject]@{ titulo = $titulo; url = $url })
}

$centralLog = Join-Path $PSScriptRoot 'AchaVagAI_Central.log'
function Write-CentralLog([string]$Mensagem) {
    try { Add-Content -LiteralPath $centralLog -Value ('{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Mensagem) -Encoding UTF8 } catch { }
}

function Mostrar-StatusLinksExcel {
    Write-Host ''
    Write-Host '  LINKS CLICÁVEIS DA PLANILHA' -ForegroundColor Cyan
    Write-Host '  O AchaVagAI configura automaticamente a abertura no Chrome ao gerar o XLSX.' -ForegroundColor Green
    Write-Host '  Você não precisa instalar nem ativar nada no menu.' -ForegroundColor Green
    Write-Host '  Se o registro automático for bloqueado pelo Windows, os links ficam' -ForegroundColor Yellow
    Write-Host '  como HTTPS convencionais e dependem do navegador padrão do sistema.' -ForegroundColor DarkGray
    Write-Host '  Para conferir/ajustar: Configurações > Aplicativos > Aplicativos padrão' -ForegroundColor White
    Write-Host '  e associe HTTP e HTTPS ao Google Chrome.' -ForegroundColor Gray
    Read-Host '  Pressione Enter para voltar ao menu'
}

function Get-ChromePath {
    $comando = Get-Command 'chrome.exe' -ErrorAction SilentlyContinue
    if ($comando -and $comando.Source -and (Test-Path -LiteralPath $comando.Source)) {
        return $comando.Source
    }
    $raizes = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
        Where-Object { -not [System.String]::IsNullOrWhiteSpace($_) }
    foreach ($raiz in $raizes) {
        $candidato = Join-Path $raiz 'Google\Chrome\Application\chrome.exe'
        if (Test-Path -LiteralPath $candidato) { return $candidato }
    }
    Write-Host ''
    Write-Host 'O Google Chrome nao foi encontrado automaticamente.' -ForegroundColor Yellow
    $manual = Read-Host 'Informe o caminho completo do chrome.exe (ou Enter para cancelar)'
    if ($manual -and (Test-Path -LiteralPath $manual)) { return $manual }
    return $null
}

function Abrir-NoChrome([string]$url, [string]$tipo) {
    if ($url -notmatch '^(https?://|file://)') {
        Write-Host 'Destino invalido; nada foi aberto.' -ForegroundColor Red
        return $false
    }
    $chrome = Get-ChromePath
    if (-not $chrome) {
        Write-Host 'Nao foi possivel localizar o Chrome. Verifique o caminho informado.' -ForegroundColor Red
        return $false
    }
    if ($tipo -eq 'painel') {
        $argumentos = '--new-window "{0}"' -f $url
    } else {
        $argumentos = '--new-tab "{0}"' -f $url
    }
    Start-Process -FilePath $chrome -ArgumentList $argumentos
    return $true
}

function Get-ExcelPath {
    $comando = Get-Command 'EXCEL.EXE' -ErrorAction SilentlyContinue
    if ($comando -and $comando.Source -and (Test-Path -LiteralPath $comando.Source)) { return $comando.Source }

    $chavesRegistro = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\excel.exe',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\excel.exe',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\excel.exe'
    )
    foreach ($chave in $chavesRegistro) {
        try {
            $registro = Get-Item -LiteralPath $chave -ErrorAction Stop
            $caminho = ([string]$registro.GetValue('')).Trim([char]34)
            if ($caminho -and (Test-Path -LiteralPath $caminho)) { return $caminho }
        } catch { }
    }

    # Office Click-to-Run registra a pasta de instalação separadamente de App Paths.
    foreach ($registroPath in @(
        'HKLM:\SOFTWARE\Microsoft\Office\ClickToRun\Configuration',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Office\ClickToRun\Configuration'
    )) {
        try {
            $cfg = Get-ItemProperty -LiteralPath $registroPath -ErrorAction Stop
            foreach ($base in @($cfg.InstallationPath, $cfg.ClientFolder)) {
                if ($base) {
                    foreach ($relativo in @('root\Office16\EXCEL.EXE', 'Office16\EXCEL.EXE')) {
                        $candidato = Join-Path $base $relativo
                        if (Test-Path -LiteralPath $candidato) { return $candidato }
                    }
                }
            }
        } catch { }
    }

    # Alguns instaladores registram apenas o comando associado ao tipo XLSX.
    foreach ($chave in @(
        'Registry::HKEY_CLASSES_ROOT\Excel.Sheet.12\shell\Open\command',
        'Registry::HKEY_CLASSES_ROOT\Excel.Sheet.8\shell\Open\command'
    )) {
        try {
            $comandoRegistro = [string](Get-Item -LiteralPath $chave -ErrorAction Stop).GetValue('')
            if ($comandoRegistro -match '^\s*"([^"]+\.exe)"') { $candidato = $Matches[1] }
            elseif ($comandoRegistro -match '^\s*(.+?\.exe)') { $candidato = $Matches[1].Trim() }
            else { $candidato = $null }
            if ($candidato -and (Test-Path -LiteralPath $candidato)) { return $candidato }
        } catch { }
    }

    $raizes = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
        Where-Object { -not [System.String]::IsNullOrWhiteSpace($_) }
    $subpastas = @(
        'Microsoft Office\root\Office16\EXCEL.EXE',
        'Microsoft Office\Office16\EXCEL.EXE',
        'Microsoft Office\Office15\EXCEL.EXE',
        'Microsoft Office\Office14\EXCEL.EXE',
        'Programs\Microsoft Office\root\Office16\EXCEL.EXE'
    )
    foreach ($raiz in $raizes) {
        foreach ($subpasta in $subpastas) {
            $candidato = Join-Path $raiz $subpasta
            if (Test-Path -LiteralPath $candidato) { return $candidato }
        }
    }
    return $null
}

function Get-LibreOfficePath {
    $comando = Get-Command 'soffice.exe' -ErrorAction SilentlyContinue
    if ($comando -and $comando.Source -and (Test-Path -LiteralPath $comando.Source)) { return $comando.Source }
    $raizes = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
        Where-Object { -not [System.String]::IsNullOrWhiteSpace($_) }
    foreach ($raiz in $raizes) {
        foreach ($relativo in @('LibreOffice\program\soffice.exe', 'Programs\LibreOffice\program\soffice.exe')) {
            $candidato = Join-Path $raiz $relativo
            if (Test-Path -LiteralPath $candidato) { return $candidato }
        }
    }
    return $null
}

function Get-WpsOfficePath {
    $comando = Get-Command 'wps.exe' -ErrorAction SilentlyContinue
    if ($comando -and $comando.Source -and (Test-Path -LiteralPath $comando.Source)) { return $comando.Source }
    $raizes = @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA) |
        Where-Object { -not [System.String]::IsNullOrWhiteSpace($_) }
    foreach ($raiz in $raizes) {
        foreach ($relativo in @(
            'Kingsoft\WPS Office\ksolaunch.exe',
            'WPS Office\ksolaunch.exe',
            'Kingsoft\WPS Office\office6\wps.exe',
            'WPS Office\office6\wps.exe'
        )) {
            $candidato = Join-Path $raiz $relativo
            if (Test-Path -LiteralPath $candidato) { return $candidato }
        }
    }
    return $null
}

function Abrir-Planilha {
    Write-CentralLog ('Menu PowerShell versão={0}; usuário={1}' -f $PSVersionTable.PSVersion, $env:USERNAME)
    if (-not (Test-Path -LiteralPath $planilhaXlsx -PathType Leaf)) {
        Write-CentralLog ('XLSX ausente: {0}' -f $planilhaXlsx)
        Write-Host ('Planilha não encontrada: {0}' -f $planilhaXlsx) -ForegroundColor Red
        return $false
    }
    $arquivo = Get-Item -LiteralPath $planilhaXlsx
    if ($arquivo.Length -lt 100) {
        Write-CentralLog ('XLSX muito pequeno/inválido: {0} bytes' -f $arquivo.Length)
        Write-Host 'A planilha parece estar vazia ou corrompida.' -ForegroundColor Red
        return $false
    }

    Write-CentralLog ('Solicitada abertura XLSX: {0}' -f $planilhaXlsx)

    # Primeiro tenta automação COM: ela abre o workbook explicitamente e não
    # depende de argumentos de linha de comando nem da associação .xlsx.
    $excelCom = $null
    try {
        try { $excelCom = [Runtime.InteropServices.Marshal]::GetActiveObject('Excel.Application') }
        catch { $excelCom = New-Object -ComObject Excel.Application -ErrorAction Stop }
        $excelCom.Visible = $true
        $excelCom.DisplayAlerts = $true
        $workbook = $excelCom.Workbooks.Open([System.IO.Path]::GetFullPath($planilhaXlsx))
        if (-not $workbook) { throw 'Excel não retornou um workbook ao abrir o arquivo.' }
        try { $excelCom.WindowState = -4137 } catch { }
        $script:excelApplicationCom = $excelCom
        $script:excelWorkbookCom = $workbook
        Write-CentralLog 'XLSX aberto via automação COM do Excel.'
        Write-Host 'Planilha aberta no Microsoft Excel.' -ForegroundColor Green
        return $true
    } catch {
        Write-CentralLog ('Falha COM Excel: {0}' -f $_.Exception.Message)
        if ($excelCom) { try { if ($excelCom.Workbooks.Count -eq 0) { $excelCom.Quit() } } catch { } }
    }

    # Segunda opção: executável físico do Excel, com o caminho do XLSX entre aspas.
    $excel = Get-ExcelPath
    if ($excel) {
        try {
            Write-CentralLog ('Tentando EXCEL.EXE: {0}' -f $excel)
            $processo = Start-Process -FilePath $excel -ArgumentList ('"{0}"' -f ([System.IO.Path]::GetFullPath($planilhaXlsx))) -WorkingDirectory $PSScriptRoot -PassThru -ErrorAction Stop
            Start-Sleep -Milliseconds 1800
            $excelAtivo = Get-Process -Name 'EXCEL' -ErrorAction SilentlyContinue
            if ($excelAtivo -or -not $processo.HasExited) {
                Write-CentralLog 'Solicitação de abertura enviada ao EXCEL.EXE.'
                Write-Host 'Solicitação enviada ao Microsoft Excel.' -ForegroundColor Green
                return $true
            }
            Write-CentralLog ('EXCEL.EXE encerrou sem manter processo. ExitCode={0}' -f $processo.ExitCode)
        } catch {
            Write-CentralLog ('Falha ao iniciar EXCEL.EXE: {0}' -f $_.Exception.Message)
            Write-Host ('Falha ao iniciar Excel: {0}' -f $_.Exception.Message) -ForegroundColor Yellow
        }
    } else {
        Write-CentralLog 'EXCEL.EXE não encontrado pelos caminhos, App Paths ou Click-to-Run.'
    }

    # Terceira opção: LibreOffice Calc.
    $libreOffice = Get-LibreOfficePath
    if ($libreOffice) {
        try {
            Write-CentralLog ('Tentando LibreOffice: {0}' -f $libreOffice)
            $processo = Start-Process -FilePath $libreOffice -ArgumentList ('--calc "{0}"' -f ([System.IO.Path]::GetFullPath($planilhaXlsx))) -WorkingDirectory $PSScriptRoot -PassThru -ErrorAction Stop
            Start-Sleep -Milliseconds 1200
            if ((Get-Process -Name 'soffice' -ErrorAction SilentlyContinue) -or -not $processo.HasExited) {
                Write-CentralLog 'Solicitação de abertura enviada ao LibreOffice Calc.'
                Write-Host 'Solicitação enviada ao LibreOffice Calc.' -ForegroundColor Green
                return $true
            }
            Write-CentralLog ('LibreOffice encerrou. ExitCode={0}' -f $processo.ExitCode)
        } catch {
            Write-CentralLog ('Falha ao iniciar LibreOffice: {0}' -f $_.Exception.Message)
            Write-Host ('Falha ao iniciar LibreOffice: {0}' -f $_.Exception.Message) -ForegroundColor Yellow
        }
    }

    # Quarta opção: WPS Office, comum em instalações sem Microsoft Excel.
    $wps = Get-WpsOfficePath
    if ($wps) {
        try {
            Write-CentralLog ('Tentando WPS Office: {0}' -f $wps)
            Start-Process -FilePath $wps -ArgumentList ('"{0}"' -f ([System.IO.Path]::GetFullPath($planilhaXlsx))) -WorkingDirectory $PSScriptRoot -ErrorAction Stop | Out-Null
            Write-Host 'Solicitação enviada ao WPS Office.' -ForegroundColor Green
            Write-CentralLog 'Solicitação de abertura enviada ao WPS Office.'
            return $true
        } catch {
            Write-CentralLog ('Falha ao iniciar WPS Office: {0}' -f $_.Exception.Message)
        }
    }

    # Última alternativa: abrir o seletor explicitamente. Não chamamos Explorer
    # nem confiamos silenciosamente na associação .xlsx, que pode estar quebrada.
    try {
        Write-CentralLog 'Abrindo seletor do Windows para escolher aplicativo XLSX.'
        $rundll = Join-Path $env:WINDIR 'System32\rundll32.exe'
        $argumentos = 'shell32.dll,OpenAs_RunDLL "{0}"' -f ([System.IO.Path]::GetFullPath($planilhaXlsx))
        Start-Process -FilePath $rundll -ArgumentList $argumentos -ErrorAction Stop | Out-Null
        Write-Host 'Escolha Excel, LibreOffice, WPS ou outro aplicativo compatível na janela do Windows.' -ForegroundColor Yellow
        Write-CentralLog 'Seletor OpenAs_RunDLL iniciado para o XLSX.'
        return $true
    } catch {
        Write-CentralLog ('Falha ao abrir seletor de aplicativo XLSX: {0}' -f $_.Exception.Message)
    }

    Write-Host 'Não consegui abrir a planilha automaticamente.' -ForegroundColor Red
    Write-Host ('Arquivo preservado em: {0}' -f $planilhaXlsx) -ForegroundColor Yellow
    Write-Host ('Diagnóstico salvo em: {0}' -f $centralLog) -ForegroundColor Yellow
    return $false
}

function Mostrar-AjudaLinks {
    Mostrar-StatusLinksExcel
}

function Mostrar-Cabecalho {
    Clear-Host
    Write-Host ''
    Write-Host '  A C H A V A G A I' -ForegroundColor Cyan
    Write-Host '  CENTRAL DE RESULTADOS' -ForegroundColor White
    Write-Host '  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━' -ForegroundColor DarkCyan
    Write-Host ('  {0} vagas disponíveis para abertura individual' -f $links.Count) -ForegroundColor Gray
    if (Test-Path -LiteralPath $planilhaXlsx) {
        Write-Host '  Planilha Excel: disponível nesta pasta' -ForegroundColor Green
    } else {
        Write-Host '  Planilha Excel: não encontrada nesta pasta' -ForegroundColor Yellow
    }
    if (Test-Path -LiteralPath $painelHtml) {
        Write-Host '  Painel HTML: disponível nesta pasta' -ForegroundColor Green
    } else {
        Write-Host '  Painel HTML: não encontrado nesta pasta' -ForegroundColor Yellow
    }
    Write-Host ''
}

$sair = $false
while (-not $sair) {
    Mostrar-Cabecalho
    Write-Host '  ESCOLHA COMO DESEJA ACESSAR OS RESULTADOS' -ForegroundColor Yellow
    Write-Host ''
    Write-Host '  [1] ' -NoNewline -ForegroundColor Green
    Write-Host 'ABRIR UMA VAGA PELO NUMERO' -ForegroundColor White
    Write-Host '      Lista numerada; abre somente a oportunidade escolhida no Chrome.' -ForegroundColor DarkGray
    Write-Host ''
    Write-Host '  [2] ' -NoNewline -ForegroundColor Cyan
    Write-Host 'ABRIR A PLANILHA EXCEL (.XLSX)' -ForegroundColor White
    Write-Host '      Tenta Excel via automação COM, executável, LibreOffice e aplicativo associado.' -ForegroundColor DarkGray
    Write-Host ''
    Write-Host '  [3] ' -NoNewline -ForegroundColor Magenta
    Write-Host 'ABRIR A PLATAFORMA INTERATIVA DE CARREIRA' -ForegroundColor White
    Write-Host '      Dashboard, favoritos, candidaturas, comparacao e consultor IA.' -ForegroundColor DarkGray
    Write-Host ''
    Write-Host '  [4] ' -NoNewline -ForegroundColor DarkYellow
    Write-Host 'ABRIR A PASTA DESTA PESQUISA' -ForegroundColor White
    Write-Host ''
    Write-Host '  [5] ' -NoNewline -ForegroundColor Yellow
    Write-Host 'AJUDA: LINKS E DIAGNÓSTICO' -ForegroundColor White
    Write-Host ''
    Write-Host '  [0] ' -NoNewline -ForegroundColor Red
    Write-Host 'SAIR' -ForegroundColor White
    Write-Host ''
    $opcao = Read-Host '  Digite 1, 2, 3, 4, 5 ou 0'

    switch ($opcao) {
        '1' {
            if ($links.Count -eq 0) {
                Write-Host 'Nenhum link de candidatura valido foi encontrado nesta pesquisa.' -ForegroundColor Yellow
                Read-Host 'Pressione Enter para voltar'
                continue
            }
            Clear-Host
            Write-Host ''
            Write-Host '  A C H A V A G A I  |  ESCOLHA UMA VAGA' -ForegroundColor Cyan
            Write-Host '  ─────────────────────────────────────────────────────────' -ForegroundColor DarkCyan
            for ($i = 0; $i -lt $links.Count; $i++) {
                Write-Host ('  {0,3}. ' -f ($i + 1)) -NoNewline -ForegroundColor Green
                Write-Host ([string]$links[$i].titulo) -ForegroundColor White
            }
            Write-Host ''
            Write-Host '  [0] Voltar ao menu principal' -ForegroundColor DarkGray
            $entrada = Read-Host '  Digite o numero da vaga'
            if ($entrada -eq '0') { continue }
            $numero = 0
            if ([int]::TryParse($entrada, [ref]$numero) -and $numero -ge 1 -and $numero -le $links.Count) {
                $selecionada = $links[$numero - 1]
                $url = [string]$selecionada.url
                if (Abrir-NoChrome $url 'vaga') {
                    Write-Host ''
                    Write-Host ('Vaga aberta no Chrome: {0}' -f $selecionada.titulo) -ForegroundColor Green
                    Start-Sleep -Milliseconds 1000
                } else {
                    Read-Host 'Pressione Enter para voltar'
                }
            } else {
                Write-Host 'Numero invalido. Nenhuma vaga foi aberta.' -ForegroundColor Yellow
                Start-Sleep -Milliseconds 1000
            }
        }
        '2' {
            $abriu = Abrir-Planilha
            if ($abriu) { Read-Host '  Planilha solicitada. Pressione Enter para voltar ao menu' }
            else { Read-Host '  Pressione Enter para voltar ao menu' }
        }
        '3' {
            if (-not (Test-Path -LiteralPath $painelHtml)) {
                Write-Host 'Painel HTML nao encontrado nesta pasta.' -ForegroundColor Yellow
                Read-Host 'Pressione Enter para voltar'
                continue
            }
            if ((Test-Path -LiteralPath $appScript) -and (Test-Path -LiteralPath $dadosPainel)) {
                $python = Get-Command 'python.exe' -ErrorAction SilentlyContinue
                if (-not $python) { $python = Get-Command 'python' -ErrorAction SilentlyContinue }
                if ($python -and $python.Source) {
                    $chrome = Get-ChromePath
                    $argumentos = '"{0}" --html "{1}" --data "{2}" --db "{3}"' -f $appScript, $painelHtml, $dadosPainel, $bancoCarreira
                    if ($chrome) { $argumentos += ' --browser "{0}"' -f $chrome }
                    Start-Process -FilePath $python.Source -ArgumentList $argumentos -WorkingDirectory (Split-Path -Parent $appScript)
                    Write-Host 'Plataforma local iniciada: acompanhamentos, favoritos, comparacao e consultor.' -ForegroundColor Green
                    Write-Host 'Uma nova janela do Python ficara aberta enquanto o painel estiver em uso.' -ForegroundColor DarkGray
                    Start-Sleep -Milliseconds 1200
                    continue
                }
                Write-Host 'Python nao encontrado. Abrindo o HTML estatico, sem SQLite/IA sob demanda.' -ForegroundColor Yellow
            }
            $caminhoCompleto = (Resolve-Path -LiteralPath $painelHtml).Path
            $urlHtml = ([System.Uri]$caminhoCompleto).AbsoluteUri
            if (Abrir-NoChrome $urlHtml 'painel') {
                Write-Host 'Painel visual solicitado ao Google Chrome.' -ForegroundColor Green
                Start-Sleep -Milliseconds 1000
            } else {
                Read-Host 'Pressione Enter para voltar'
            }
        }
        '4' {
            Start-Process -FilePath 'explorer.exe' -ArgumentList ('"{0}"' -f $PSScriptRoot)
        }
        '5' { Mostrar-AjudaLinks }
        '0' { $sair = $true }
        default {
            Write-Host 'Opcao invalida. Escolha 1, 2, 3, 4, 5 ou 0.' -ForegroundColor Yellow
            Start-Sleep -Milliseconds 1000
        }
    }
}
Write-Host ''
Write-Host 'Obrigado por usar o AchaVagAI.' -ForegroundColor Cyan
Start-Sleep -Milliseconds 500
""".replace("__PAYLOAD__", payload).replace("__HTML_NAME__", html_nome_b64).replace("__XLSX_NAME__", xlsx_nome_b64).replace("__DATA_NAME__", data_nome_b64).replace("__APP_SCRIPT__", app_script_b64)

    bat = f'''@echo off
setlocal EnableExtensions
chcp 65001 >nul
color 0B
title AchaVagAI - Central de Resultados
cls
echo.
echo   ============================================================
echo                 A C H A V A G A I
echo               CENTRAL DE RESULTADOS
echo   ============================================================
echo.
echo   Escolha como deseja consultar suas oportunidades:
echo.
echo     [1] Vaga individual pelo numero
echo     [2] Planilha Excel (.xlsx)
echo     [3] Plataforma interativa de carreira (dashboard + acompanhamento)
echo     [4] Pasta desta pesquisa
echo     [5] Ajuda: links e diagnostico
echo     [0] Sair
echo.
echo   Abrindo o menu interativo...
echo.
set "SCRIPT=%~dp0{caminho_ps1.name}"
if not exist "%SCRIPT%" (
  color 0C
  echo   ERRO: arquivo auxiliar nao encontrado:
  echo   {caminho_ps1.name}
  echo.
  pause
  exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%"
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
'''
    caminho_ps1.write_text(ps1, encoding="utf-8-sig")
    caminho_bat.write_text(bat, encoding="utf-8")
    return caminho_bat, caminho_ps1

def montar_planilha(
    ranking: list,
    mensagens: list,
    novas: set[int] | None = None,
    termos_busca: list[str] | tuple[str, ...] | None = None,
    perfil=None,
    nota_minima: float | None = None,
) -> Workbook:
    novas = novas or set()
    wb = Workbook()
    # A aba principal contém somente vagas com data de publicação interpretável.
    verificadas = selecionar_vagas_aba_principal(ranking)
    sem_data = [item for item in ranking if idade_em_dias(getattr(item[0], "data_publicacao", "")) is None]

    todas_classificadas = [(item, classificar_vaga(item[0], termos_busca, perfil)) for item in ranking]
    diretas = [item for item, categoria in todas_classificadas
               if categoria == "Pesquisa direta" and idade_em_dias(getattr(item[0], "data_publicacao", "")) is not None]
    compativeis = [item for item, categoria in todas_classificadas
                   if categoria == "Compatível com currículo" and idade_em_dias(getattr(item[0], "data_publicacao", "")) is not None]
    alternativas = [item for item, categoria in todas_classificadas
                    if categoria == "Alternativa" and idade_em_dias(getattr(item[0], "data_publicacao", "")) is not None]

    # Mantém o nome tradicional da primeira aba para não quebrar o fluxo do usuário.
    ws = wb.active
    ws.title = "Vagas"
    _preencher_aba(wb, "Cargos pesquisados", diretas, novas, termos_busca, perfil, nota_minima=nota_minima)
    _preencher_aba(wb, "Compatíveis", compativeis, novas, termos_busca, perfil, nota_minima=nota_minima)
    _preencher_aba(wb, "Alternativas", alternativas, novas, termos_busca, perfil, nota_minima=nota_minima)
    _preencher_aba(wb, "Data não confirmada", sem_data, novas, termos_busca, perfil, nota_minima=nota_minima)
    _preencher_aba(wb, "Todas as vagas", ranking, novas, termos_busca, perfil, nota_minima=nota_minima)

    # Principal: apenas publicações com data interpretável. A coluna de status mantém
    # explícito o que foi validado temporalmente.
    _preencher_aba_em_worksheet(ws, verificadas, novas, termos_busca, perfil, nota_minima)
    _aba_ajuda(wb)

    if mensagens:
        ws2 = wb.create_sheet("Mensagens de Candidatura")
        colunas2 = ["Cargo / Título", "Link", "Mensagem sugerida"]
        ws2.append(colunas2)
        _formatar_cabecalho(ws2, len(colunas2))
        for vaga, _pontuacao, mensagem in mensagens:
            ws2.append([_texto_seguro_excel(getattr(vaga, "titulo", "")), "", _texto_seguro_excel(mensagem)])
            linha = ws2.max_row
            _colocar_link(ws2.cell(row=linha, column=2), getattr(vaga, "link", ""), permitir_netvagas=str(getattr(vaga, "fonte", "")).casefold() == "jooble")
            ws2.cell(row=linha, column=3).alignment = Alignment(wrap_text=True, vertical="top")
        ws2.column_dimensions["A"].width = 45
        ws2.column_dimensions["B"].width = 62
        ws2.column_dimensions["C"].width = 90
        ws2.freeze_panes = "A2"
    return wb


def _preencher_aba_em_worksheet(
    ws, itens: list[tuple], novas: set[int], termos_busca, perfil, nota_minima: float | None = None
) -> None:
    ws.append(_COLUNAS)
    _formatar_cabecalho(ws, len(_COLUNAS))
    for item in itens:
        valores, _categoria, _data_confirmada, link = _linha_vaga(
            item, novas, termos_busca, perfil, nota_minima
        )
        ws.append(valores)
        linha = ws.max_row
        _colocar_link(ws.cell(row=linha, column=9), link, permitir_netvagas=str(getattr(item[0], "fonte", "")).casefold() == "jooble")
        nota = ws.cell(row=linha, column=1)
        nota.alignment = Alignment(horizontal="center", vertical="center")
        nota.fill = _VERDE if item[1] >= 80 else (_AMARELO if item[1] >= 50 else _VERMELHO)
        ws.cell(row=linha, column=2).alignment = Alignment(horizontal="center")
        ws.cell(row=linha, column=8).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=linha, column=10).fill = _AZUL_CLARO
        ws.cell(row=linha, column=11).alignment = Alignment(horizontal="center")
        ws.row_dimensions[linha].height = 42
    larguras = {
        1: 14, 2: 8, 3: 50, 4: 26, 5: 22, 6: 21, 7: 18, 8: 60, 9: 62,
        10: 25, 11: 18, 12: 34, 13: 30,
    }
    for indice, largura in larguras.items():
        ws.column_dimensions[get_column_letter(indice)].width = largura
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:M{max(ws.max_row, 1)}"


def _preparar_links_excel_windows(ranking: list, mensagens: list) -> None:
    """Configura automaticamente hyperlinks clicáveis no Windows.

    Registra achavagai:// no HKCU durante a geração do XLSX. Assim, o usuário
    não precisa abrir a Central nem escolher uma opção de instalação. Se o
    registro não puder ser feito, usa hyperlinks HTTPS convencionais.
    """
    global _PROTOCOLO_WINDOWS_ATIVO, _STATUS_PROTOCOLO_WINDOWS
    if sys.platform != "win32":
        _PROTOCOLO_WINDOWS_ATIVO = True
        _STATUS_PROTOCOLO_WINDOWS = None
        return

    tem_link = False
    for vaga, *_ in ranking:
        permitir_netvagas = str(getattr(vaga, "fonte", "")).casefold() == "jooble"
        if _url_http_valida(getattr(vaga, "link", ""), permitir_netvagas=permitir_netvagas):
            tem_link = True
            break
    if not tem_link:
        for vaga, *_ in mensagens:
            permitir_netvagas = str(getattr(vaga, "fonte", "")).casefold() == "jooble"
            if _url_http_valida(getattr(vaga, "link", ""), permitir_netvagas=permitir_netvagas):
                tem_link = True
                break

    if not tem_link:
        _PROTOCOLO_WINDOWS_ATIVO = False
        _STATUS_PROTOCOLO_WINDOWS = None
        return

    ativo, mensagem = _registrar_protocolo_windows()
    _PROTOCOLO_WINDOWS_ATIVO = ativo
    _STATUS_PROTOCOLO_WINDOWS = (ativo, mensagem)


def salvar_excel(
    ranking: list,
    mensagens: list,
    caminho: str | Path,
    novas: set[int] | None = None,
    termos_busca: list[str] | tuple[str, ...] | None = None,
    perfil=None,
    nota_minima: float | None = None,
) -> Path:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    _preparar_links_excel_windows(ranking, mensagens)
    wb = montar_planilha(ranking, mensagens, novas, termos_busca, perfil, nota_minima)
    destino = caminho
    try:
        wb.save(destino)
    except PermissionError:
        for numero in range(2, 100):
            alternativo = caminho.with_name(f"{caminho.stem}_{numero}{caminho.suffix}")
            try:
                wb.save(alternativo)
                destino = alternativo
                break
            except PermissionError:
                continue
        else:
            raise

    # Ajuda explícita para casos em que Windows abre o Explorador ao clicar em HTTPS.
    try:
        _gerar_atalho_chrome(destino, ranking)
    except OSError:
        # A planilha já está salva; falha ao escrever o atalho auxiliar não invalida o XLSX.
        pass
    return destino
