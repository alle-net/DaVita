import json
import logging
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

# ── Auto-detect venv ────────────────────────────────────────────────────────
_SCRIPT_DIR = Path(__file__).resolve().parent

LOG = logging.getLogger("tasy_1033")
if not LOG.handlers:
    LOG.setLevel(logging.INFO)
    LOG.propagate = False
    _console_handler = logging.StreamHandler(sys.stdout)
    _console_handler.setFormatter(logging.Formatter("%(message)s"))
    LOG.addHandler(_console_handler)

_VENV_PYTHON = _SCRIPT_DIR / "venv" / "Scripts" / "python.exe"
if not _VENV_PYTHON.exists():
    _VENV_PYTHON = _SCRIPT_DIR / ".venv" / "Scripts" / "python.exe"
if sys.prefix == sys.base_prefix and _VENV_PYTHON.exists():
    # Não estamos no venv — relança com o Python do venv
    LOG.info(f"[VENV] Reinterpretando com {_VENV_PYTHON} ...")
    result = subprocess.run([str(_VENV_PYTHON)] + sys.argv, cwd=str(_SCRIPT_DIR))
    raise SystemExit(result.returncode)
# ─────────────────────────────────────────────────────────────────────────────

if not any(isinstance(h, logging.FileHandler) for h in LOG.handlers):
    try:
        _log_dir = _SCRIPT_DIR / "output"
        _log_dir.mkdir(exist_ok=True)
        _file_handler = logging.FileHandler(_log_dir / "tasy_1033.log", encoding="utf-8")
        _file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        LOG.addHandler(_file_handler)
    except Exception:
        pass

from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.edge.options import Options
from selenium.common.exceptions import InvalidSessionIdException, WebDriverException
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from certificado_handler import NativeDialogHandler
from encoding_utils import decodificar_bytes

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
OUTPUT_DIR = BASE_DIR / "output"
RELATORIO_CODIGO = "1033"


def pasta_downloads_1033(limpar: bool = False) -> Path:
    """Pasta 1033 na area de Downloads. Se ja existe e limpar=True, apaga
    todos os arquivos dentro dela; se nao existe, cria."""
    p = Path.home() / "Downloads" / "1033"
    p.mkdir(parents=True, exist_ok=True)
    if limpar:
        apagados = 0
        for f in p.iterdir():
            try:
                if f.is_file() or f.is_symlink():
                    f.unlink()
                    apagados += 1
            except Exception:
                pass
        LOG.info(f"[ARQ] Pasta 1033 limpa: {apagados} arquivo(s) removido(s)")
    return p


MARCADOR_PERIODO = ".periodo.json"


def ler_marcador_periodo() -> tuple[str, str] | None:
    """Le o periodo da ultima rodada gravado em 1033/.periodo.json."""
    caminho = pasta_downloads_1033() / MARCADOR_PERIODO
    try:
        cfg = json.loads(caminho.read_text(encoding="utf-8"))
        inicio = str(cfg["data_inicial"]).strip()
        fim = str(cfg["data_final"]).strip()
        if inicio and fim:
            return inicio, fim
    except Exception:
        pass
    return None


def gravar_marcador_periodo(inicio: str, fim: str) -> None:
    """Grava o periodo da rodada atual para permitir retomada segura."""
    caminho = pasta_downloads_1033() / MARCADOR_PERIODO
    try:
        payload = {
            "data_inicial": inicio,
            "data_final": fim,
            "atualizado": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        caminho.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception as e:
        LOG.info(f"[CFG-AVISO] Falha ao gravar marcador de periodo: {e}")


def planejar_rodada_1033(
    pular_existentes: bool, inicio: str, fim: str
) -> tuple[bool, bool, tuple[str, str] | None]:
    """Decide se limpa a pasta 1033 antes da rodada.

    Retorna (limpar, mesmo_periodo, marcador). So retoma (nao limpa) quando
    pular_existentes=True E o marcador e exatamente o periodo atual.
    """
    marcador = ler_marcador_periodo()
    mesmo_periodo = marcador == (inicio, fim)
    limpar = (not pular_existentes) or (not mesmo_periodo)
    return limpar, mesmo_periodo, marcador


def sanitizar_nome(nome: str) -> str:
    n = re.sub(r"[\\/:*?\"<>|]+", "_", nome.strip())
    n = re.sub(r"\s+", " ", n).strip()
    return n[:120] if n else "estabelecimento"


def norm_nome(s: str) -> str:
    """Normaliza p/ comparacao: minusculas, espacos colapsados, sem acento."""
    s = " ".join((s or "").split()).lower()
    return "".join(c for c in unicodedata.normalize("NFKD", s)
                   if not unicodedata.combining(c))


def safe_click(driver, el) -> bool:
    try:
        el.click()
        return True
    except Exception:
        try:
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
            time.sleep(0.3)
            driver.execute_script("arguments[0].click();", el)
            return True
        except Exception:
            return False


def clicar_por_texto(driver, timeout: int, *textos, tag: str = "button") -> bool:
    """Clica no primeiro elemento visivel cujo texto exato (case-insensitive) bata."""
    # Otimizacao: tag="*" varria o DOM inteiro (//*) 2x por passada — muito
    # lento na home do Tasy. Agora tenta tags clicaveis primeiro.
    tags = ["a", "button", "div", "span", "li"] if tag == "*" else [tag]
    deadline = time.time() + timeout
    while time.time() < deadline:
        for t in tags:
            for txt in textos:
                try:
                    els = driver.find_elements(
                        By.XPATH,
                        f"//{t}[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='{txt.lower()}']",
                    )
                    for el in els:
                        try:
                            if el.is_displayed() and el.is_enabled() and safe_click(driver, el):
                                LOG.info(f"[NAV] Clicado {t} '{txt}'")
                                return True
                        except Exception:
                            continue
                except Exception:
                    pass
        # fallback parcial: contem o texto (so nas mesmas tags)
        for t in tags:
            for txt in textos:
                try:
                    els = driver.find_elements(By.XPATH, f"//{t}[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'{txt.lower()}')]")
                    for el in els:
                        try:
                            if el.is_displayed() and el.is_enabled() and safe_click(driver, el):
                                LOG.info(f"[NAV] Clicado {t} (contem) '{txt}'")
                                return True
                        except Exception:
                            continue
                except Exception:
                    pass
        time.sleep(0.3)
    return False


def load_params() -> dict:
    with open(CONFIG_PATH, encoding="utf-8-sig") as f:
        return json.load(f)


def carregar_periodo() -> tuple[str, str]:
    """Le o periodo global (topo de config.json), unico para Intus e Tasy.

    Valida o formato dd/mm/aaaa e a ordem das datas (mesmas regras do Intus).
    Retorna ("", "") em caso de erro para o fluxo abortar antes de baixar.
    """
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            cfg = json.load(f)
        inicio = str(cfg.get("data_inicial", "")).strip()
        fim = str(cfg.get("data_final", "")).strip()
    except Exception:
        return "", ""
    try:
        d_inicio = datetime.strptime(inicio, "%d/%m/%Y")
        d_fim = datetime.strptime(fim, "%d/%m/%Y")
    except ValueError:
        LOG.info("[ERRO] data_inicial/data_final em config.json devem ser dd/mm/aaaa")
        return "", ""
    if d_inicio > d_fim:
        LOG.info("[ERRO] data_inicial nao pode ser posterior a data_final")
        return "", ""
    return d_inicio.strftime("%d/%m/%Y"), d_fim.strftime("%d/%m/%Y")


def make_driver(timeout: int) -> webdriver.Edge:
    options = Options()
    options.add_argument("--start-maximized")
    options.add_argument("--disable-notifications")
    # Suprime bubble "Bloquear/Permitir — Acessar outros aplicativos"
    # (permissao de protocolo externo / app). Auto-nega sem exibir o bubble.
    options.add_argument("--deny-permission-prompts")
    options.add_argument("--disable-features=PermissionChip,PermissionPredictionService")
    dl_dir = str(Path.home() / "Downloads")
    options.add_experimental_option("prefs", {
        "profile.default_content_setting_values.notifications": 2,
        "profile.default_content_setting_values.automatic_downloads": 1,
        "profile.default_content_setting_values.protocol_handler": 2,
        "download.default_directory": dl_dir,
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        # 18/09: o .xls do Tasy (TSV com extensao falsa) cai no bloqueio
        # "nao foi possivel verificar virus" do Edge/SmartScreen. Origem e
        # conhecida (digisystem.cloud), entao desliga a verificacao p/ nao
        # faltar arquivo. Revisar se o RPA passar a baixar de outras fontes.
        "safebrowsing.enabled": False,
        "safebrowsing.disable_download_protection": True,
    })
    options.add_argument("--safebrowsing-disable-download-protection")
    options.add_argument(
        '--auto-select-certificate-for-urls=' + json.dumps([
            {
                "pattern": "https://cert.sso.davita.com/*",
                "filter": {
                    "ISSUER": {"CN": "DaVita.corp Intermediate CA"}
                },
            }
        ])
    )
    options.page_load_strategy = "none"
    driver = webdriver.Edge(options=options)
    driver.set_page_load_timeout(timeout)
    driver.command_executor.set_timeout(min(timeout, 10))
    return driver


def find_element(driver, timeout: int, *locators, per_locator: float = 2.0):
    """Busca rapida: timeout total respeitado, cada locator tenta no max per_locator."""
    deadline = time.time() + timeout
    for by, value in locators:
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        try:
            element = WebDriverWait(driver, min(per_locator, remaining)).until(
                EC.element_to_be_clickable((by, value))
            )
            return element
        except Exception:
            continue
    return None


def is_driver_alive(driver) -> bool:
    """Retorna False se o usuario fechou o navegador / sessao caiu."""
    try:
        _ = driver.window_handles
        return True
    except Exception:
        return False


_SHOTS_SUCESSO = False  # main() liga via automacao.fotos_sucesso (default: so erros)


def take_screenshot(driver, name: str, force: bool = False) -> Path | None:
    # Otimizacao 18/09: em rodada normal so erros (nome erro_*) geram PNG.
    if not force and not _SHOTS_SUCESSO and not name.startswith("erro_"):
        return None
    try:
        if not is_driver_alive(driver):
            return None
    except Exception:
        return None
    try:
        OUTPUT_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = OUTPUT_DIR / f"{name}_{stamp}.png"
        driver.save_screenshot(str(path))
        return path
    except (InvalidSessionIdException, WebDriverException, OSError, ConnectionError):
        return None
    except Exception:
        return None


def click_ok_in_popup(driver, timeout: int = 2) -> bool:
    # 1 wait unico para checkbox (curto, nao bloqueia)
    try:
        checkbox = WebDriverWait(driver, 1).until(
            EC.element_to_be_clickable((By.ID, "do-not-ask-again"))
        )
        if not checkbox.is_selected():
            try:
                checkbox.click()
            except Exception:
                pass
    except Exception:
        pass

    # 1 wait unico com UNION de XPaths (ok/okay/fechar) — em vez de 4+ waits
    xpath_union = (
        "//button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='ok']"
        " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='okay']"
        " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='fechar']"
        " | //button[contains(@class,'gwt-Button')]"
    )
    try:
        btn = WebDriverWait(driver, timeout).until(
            EC.element_to_be_clickable((By.XPATH, xpath_union))
        )
        btn.click()
        return True
    except Exception:
        return False


def close_recorded_dialog(driver, timeout: int = 2) -> bool:
    """Fecha o dialogo HTML registrado durante a navegacao manual."""
    try:
        button = WebDriverWait(driver, timeout).until(
            EC.element_to_be_clickable(
                (
                    By.CSS_SELECTOR,
                    "#ngdialog1 tasy-wdlgpanel-button button.gwt-Button.btn-gray",
                )
            )
        )
        if button.text.strip().lower() == "fechar":
            button.click()
            LOG.info("[INFO] Dialogo HTML registrado fechado")
            return True
    except Exception:
        pass
    return False


def fechar_popups_pos_login(driver, timeout_total: int = 15, per_wait: float = 1.0) -> int:
    """Fechador generico dos 2 popups pos-login (ngdialog / gwt / dialog).

    Estrategia sem waits longos: usa find_elements (retorno imediato) em loop
    ate timeout_total, fechando em sequencia. Retorna qtd fechada.
    Nao mexe no fluxo de login — so fecha o que estiver visivel.
    """
    xpath_botoes = (
        "//button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='fechar']"
        " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='ok']"
        " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='okay']"
        " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='entendi']"
    )
    css_close_icons = [
        ".ngdialog-close",
        "[class*='ngdialog-close']",
        "[class*='dialog-close']",
        "button[aria-label='Fechar']",
        "button[aria-label='Close']",
        "[title='Fechar']",
    ]
    deadline = time.time() + timeout_total
    fechados = 0
    passadas_sem_popup = 0
    while time.time() < deadline:
        if not is_driver_alive(driver):
            break
        clicou_nesta_passada = False
        # Marca "nao perguntar / nao perguntar novamente" por ID ou por texto
        # (TasyNative usa checkbox sem id, so com label "Não perguntar novamente")
        try:
            for cb in driver.find_elements(By.XPATH, "//input[@type='checkbox']"):
                try:
                    if not cb.is_displayed():
                        continue
                    marcar = False
                    if cb.get_attribute("id") == "do-not-ask-again":
                        marcar = True
                    else:
                        try:
                            label_txt = (
                                cb.find_element(By.XPATH, "./following-sibling::*[1]").text
                                + " " + cb.find_element(By.XPATH, "./parent::*").text
                            ).lower()
                            if "n" in label_txt and "perguntar" in label_txt:
                                marcar = True
                        except Exception:
                            pass
                    if marcar and not cb.is_selected():
                        cb.click()
                        LOG.info("[POPUP] Checkbox 'nao perguntar' marcado")
                except Exception:
                    pass
        except Exception:
            pass
        # Diagnostico: despeja botoes visiveis 1x por passada sem popup fechado
        # (ajuda a mapear o seletor exato do TasyNative)
        # 1) Botoes Fechar/OK/gwt — texto manda, independente de ancestor
        # (o TasyNative nao usa ngdialog/gwt-Button, entao a trava antiga
        # impedia o clique; agora texto esperado sempre fecha)
        try:
            botoes = driver.find_elements(By.XPATH, xpath_botoes)
        except Exception:
            botoes = []
        for btn in botoes:
            try:
                if not btn.is_displayed() or not btn.is_enabled():
                    continue
                txt = (btn.text or "").strip().lower()
                # Restrito a textos exatos (evita falso positivo 'copiar url')
                if txt not in ("fechar", "ok", "okay", "entendi"):
                    continue
                # Nunca clicar em "Abrir o processo de download" (nao esta no xpath)
                try:
                    btn.click()
                except Exception:
                    driver.execute_script("arguments[0].click();", btn)
                fechados += 1
                clicou_nesta_passada = True
                LOG.info(f"[POPUP] Fechado ({fechados}): '{txt or btn.get_attribute('class')}'")
                time.sleep(1.0)
                break  # revarre a pagina para pegar o 2o popup em sequencia
            except Exception:
                continue
        if clicou_nesta_passada:
            passadas_sem_popup = 0
            continue
        # 2) Icones X de fechar (sem wait)
        for css in css_close_icons:
            try:
                for el in driver.find_elements(By.CSS_SELECTOR, css):
                    try:
                        if el.is_displayed() and el.is_enabled():
                            try:
                                el.click()
                            except Exception:
                                driver.execute_script("arguments[0].click();", el)
                            fechados += 1
                            clicou_nesta_passada = True
                            LOG.info(f"[POPUP] Fechado via icone ({fechados}): '{css}'")
                            time.sleep(1.0)
                            break
                    except Exception:
                        continue
                if clicou_nesta_passada:
                    break
            except Exception:
                continue
        if clicou_nesta_passada:
            passadas_sem_popup = 0
            continue
        passadas_sem_popup += 1
        # Early-exit: 2 passadas seguidas sem nada = sem mais popups.
        # Evita ficar parado os 15s cheios apos fechar (era a lentidao pos-popup).
        if passadas_sem_popup >= 2:
            break
        time.sleep(per_wait)
    return fechados


def diagnosticar_popups(driver, tag: str) -> None:
    """Lista botoes/inputs visiveis para mapear o seletor exato (TasyNative)."""
    try:
        OUTPUT_DIR.mkdir(exist_ok=True)
        path = OUTPUT_DIR / "diagnostico_popups.txt"
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n===== {tag} {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
            for btn in driver.find_elements(By.XPATH, "//button | //input[@type='checkbox'] | //a[contains(@class,'close')]"):
                try:
                    if not btn.is_displayed():
                        continue
                    f.write(
                        f"tag={btn.tag_name} text={(btn.text or '').strip()[:80]!r} "
                        f"id={btn.get_attribute('id')!r} class={btn.get_attribute('class')!r}\n"
                    )
                except Exception:
                    continue
        LOG.info(f"[DIAG] Botoes visiveis registrados em {path.name}")
    except Exception as e:
        LOG.info(f"[DIAG] Falha no diagnostico: {e}")


def handle_user_selection(driver, timeout: int = 2) -> bool:
    """Trata tela de seleção de usuário pós-login (versao rapida, 1-2 waits)."""
    try:
        user_select = find_element(
            driver,
            1,
            (By.XPATH, "//select[contains(@id,'user') or contains(@name,'user')]"),
            (By.CSS_SELECTOR, "select"),
            per_locator=1.0,
        )
        if user_select:
            LOG.info("[INFO] Dropdown de usuário encontrado, selecionando...")
            from selenium.webdriver.support.ui import Select
            try:
                Select(user_select).select_by_index(1)
                time.sleep(0.5)
            except Exception:
                pass

        xpath_union = (
            "//button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='ok']"
            " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='confirmar']"
            " | //button[normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))='avançar']"
            " | //button[contains(@class,'gwt-Button')]"
        )
        btn = WebDriverWait(driver, timeout).until(
            EC.element_to_be_clickable((By.XPATH, xpath_union))
        )
        btn.click()
        LOG.info("[INFO] Botão de confirmação clicado na seleção de usuário")
        return True
    except Exception:
        return False


def carregar_estabelecimentos() -> list:
    """Le ListaEstabelecimentos.xlsx (aba Lista). Retorna [{nome}].

    Periodo agora e GLOBAL em config.json (data_inicial/data_final), o mesmo
    range usado pelo Intus. Colunas inicio/fim
    na planilha sao ignoradas se ainda existirem.
    """
    import pandas as pd

    params = load_params()
    entrada = params.get("entrada", {})
    xlsx = BASE_DIR / entrada.get("arquivo_estabelecimentos", "ListaEstabelecimentos.xlsx")
    # Nome da aba case-insensitive ('lista' vs 'Lista')
    aba_cfg = (entrada.get("planilha", "lista") or "lista")
    try:
        xls_abas = pd.ExcelFile(xlsx)
        real = next((s for s in xls_abas.sheet_names if s.lower() == aba_cfg.lower()), aba_cfg)
    except Exception:
        real = aba_cfg
    df = pd.read_excel(xlsx, sheet_name=real)
    df.columns = [str(c).strip() for c in df.columns]
    # Coluna de nome: tenta ds_estabelecimento ou primeira coluna
    col_nome = None
    for cand in ("ds_estabelecimento", "estabelecimento", "nome", "unidade"):
        for c in df.columns:
            if c.lower() == cand:
                col_nome = c
                break
    if col_nome is None:
        col_nome = df.columns[0]

    lista = []
    for _, row in df.iterrows():
        nome = str(row[col_nome]).strip()
        if not nome or nome.lower() == "nan":
            continue
        lista.append({"nome": nome})
    LOG.info(f"[DADOS] {len(lista)} estabelecimentos carregados de {xlsx.name}")
    return lista


def navegar_ate_relatorio_1033(driver, timeout: int = 20) -> bool:
    """Passos 1-6: direto Utilitarios > Impressao de relatorios > codigo 1033 > filtro > abrir."""
    LOG.info("[5/7] Navegando ate impressao de relatorios...")
    take_screenshot(driver, "05a_home")
    # 1) Aba Utilitarios (direto, timeout curto)
    if not clicar_por_texto(driver, 5, "Utilitários", "Utilitarios", tag="*"):
        LOG.info("[ERRO] Aba Utilitarios nao encontrada")
        take_screenshot(driver, "erro_aba_utilitarios")
        return False
    time.sleep(1.0)
    take_screenshot(driver, "05b_utilitarios")
    # 2) Impressao de relatorios (direto, timeout curto)
    if not clicar_por_texto(driver, 5, "Impressão de relatórios", "Impressao de relatorios", "Impressao de Relatorios", tag="*"):
        LOG.info("[ERRO] 'Impressao de relatorios' nao encontrado")
        take_screenshot(driver, "erro_impressao_relatorios")
        return False
    time.sleep(1.0)
    take_screenshot(driver, "05c_impressao")
    # 3) Textbox codigo = 1033
    codigo_ok = False
    for xp in ("//input[contains(translate(@placeholder,'CODIGO','codigo'),'codigo')]",
               "//label[contains(translate(.,'CODIGO','codigo'),'digo')]/following::input[1]",
               "//span[contains(translate(.,'CODIGO','codigo'),'digo')]/following::input[1]",
               "//input[@type='text']"):
        try:
            els = driver.find_elements(By.XPATH, xp)
            for el in els:
                try:
                    if el.is_displayed() and el.is_enabled():
                        el.clear()
                        el.send_keys(RELATORIO_CODIGO)
                        codigo_ok = True
                        LOG.info(f"[NAV] Codigo 1033 digitado ({xp[:40]})")
                        break
                except Exception:
                    continue
            if codigo_ok:
                break
        except Exception:
            continue
    if not codigo_ok:
        LOG.info("[ERRO] Textbox codigo nao encontrado")
        take_screenshot(driver, "erro_codigo_1033")
        return False
    time.sleep(1)
    # 4) Check 'Relatorios do Usuario' / 'Relatórios do Usuário'
    try:
        for xp in ("//label[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'relat') and contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'usu')]",
                   "//span[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'relat') and contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'usu')]"):
            for lab in driver.find_elements(By.XPATH, xp):
                try:
                    if lab.is_displayed():
                        try:
                            cb = lab.find_element(By.XPATH, "./preceding::input[@type='checkbox'][1] | .//input[@type='checkbox']")
                        except Exception:
                            cb = None
                        if cb is not None:
                            try:
                                if not cb.is_selected():
                                    safe_click(driver, cb)
                                LOG.info("[NAV] Check Relatorios do Usuario marcado")
                            except Exception:
                                safe_click(driver, lab)
                        else:
                            safe_click(driver, lab)
                        break
                except Exception:
                    continue
    except Exception:
        pass
    take_screenshot(driver, "05d_filtro_1033")
    # 5) Botao Filtrar
    if not clicar_por_texto(driver, 10, "Filtrar", tag="button"):
        LOG.info("[ERRO] Botao Filtrar nao encontrado")
        take_screenshot(driver, "erro_filtrar")
        return False
    time.sleep(3)
    take_screenshot(driver, "05e_resultado_filtro")
    # 6) Abrir o relatorio — REPLAY 18/09: seleciona a linha CATE-1033 (1 clique)
    # e clica no botao Imprimir #handlebar-1093435 (gravado). Fallback: duplo clique.
    def _relatorio_abriu() -> bool:
        """True se saiu da Lista e entrou nos Parametros do relatorio."""
        try:
            body_txt = (driver.find_element(By.TAG_NAME, "body").text or "").lower()
        except Exception:
            return False
        marcadores_fortes = (
            "data inicio do periodo", "dimensões", "dimensoes",
            "filtro avançado", "filtro avancado",
            "sem titulo", "sem título", "ambos",
        )
        return any(m in body_txt for m in marcadores_fortes)

    # Seleciona a linha do CATE-1033 (nos-folha, sem casar ancestral)
    alvos = []
    try:
        for el in driver.find_elements(By.XPATH, "//*[contains(text(),'CATE-1033')]"):
            try:
                if not el.is_displayed():
                    continue
                txt = (el.text or "").strip()
                if "CATE-1033" not in txt:
                    continue
                alvos.append((len(txt), el))
            except Exception:
                continue
    except Exception:
        pass
    alvos.sort(key=lambda t: t[0])
    vistos = set()
    linha = None
    for _, el in alvos:
        try:
            if el.id not in vistos:
                vistos.add(el.id)
                linha = el
                break
        except Exception:
            continue
    if linha is None:
        LOG.info("[ERRO] Relatorio CATE-1033 nao encontrado na grade")
        take_screenshot(driver, "erro_relatorio_nao_achado")
        return False
    try:
        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", linha)
        time.sleep(0.5)
        safe_click(driver, linha)
        time.sleep(1.0)
        LOG.info("[NAV] Linha CATE-1033 selecionada (1 clique)")
    except Exception:
        pass

    # Via principal gravada: botao Imprimir
    aberto = False
    try:
        btn_imp = WebDriverWait(driver, 8).until(
            EC.element_to_be_clickable((By.ID, "handlebar-1093435")))
        try:
            btn_imp.click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn_imp)
        LOG.info("[NAV] Botao Imprimir #handlebar-1093435 clicado (replay 18/09)")
    except Exception:
        LOG.info("[NAV-AVISO] #handlebar-1093435 nao achado, fallback duplo clique...")
        try:
            ActionChains(driver).double_click(linha).perform()
        except Exception:
            pass
    time.sleep(3)
    take_screenshot(driver, "06_relatorio_aberto")
    if _relatorio_abriu():
        LOG.info("[NAV] Relatorio CATE-1033 ABERTO via Imprimir")
        return True
    # Fallback: ENTER / Visualizar
    try:
        ActionChains(driver).double_click(linha).perform()
        time.sleep(0.8)
        try:
            linha.send_keys(Keys.ENTER)
        except Exception:
            pass
        time.sleep(3)
        if _relatorio_abriu():
            LOG.info("[NAV] Relatorio ABERTO no fallback")
            return True
    except Exception as e:
        LOG.info(f"[NAV] Fallback falhou: {e}")
    LOG.info("[ERRO] Relatorio nao abriu — veja 06_relatorio_aberto.png")
    try:
        diagnosticar_popups(driver, "RELATORIO_NAO_ABRIU")
    except Exception:
        pass
    return False


def preencher_datas_e_titulos(driver, inicio: str, fim: str) -> bool:
    """Passo 7-8: datas Inicio/Final (1x, global) + titulos=Ambos. Pula se ja preenchido."""
    LOG.info(f"[6/7] Preenchendo periodo {inicio} a {fim} + titulos=Ambos...")
    ok_ini = ok_fim = False
    # Localiza inputs de data por label proximo (pula se valor ja confere)
    for rotulo, valor in (("inicio", inicio), ("início", inicio), ("final", fim), ("fim", fim)):
        if not valor:
            continue
        try:
            labs = driver.find_elements(By.XPATH,
                f"//label[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'{rotulo}')]"
                f" | //span[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'{rotulo}')]")
            for lab in labs:
                try:
                    if not lab.is_displayed():
                        continue
                    inp = lab.find_element(By.XPATH, "./following::input[1]")
                    if inp.is_displayed() and inp.is_enabled():
                        try:
                            atual = (inp.get_attribute("value") or "").strip()
                        except Exception:
                            atual = ""
                        if atual == valor:
                            LOG.info(f"[FILTRO] {rotulo} ja={valor} (pulado)")
                            if rotulo.startswith("ini") or "nici" in rotulo:
                                ok_ini = True
                            else:
                                ok_fim = True
                            break
                        inp.clear()
                        inp.send_keys(valor)
                        inp.send_keys(Keys.TAB)
                        LOG.info(f"[FILTRO] {rotulo}={valor}")
                        if rotulo.startswith("ini") or "nici" in rotulo:
                            ok_ini = True
                        else:
                            ok_fim = True
                        break
                except Exception:
                    continue
        except Exception:
            continue
    # Fallback: dois primeiros inputs de data visiveis (tambem com guard)
    if not (ok_ini and ok_fim):
        try:
            datas = [e for e in driver.find_elements(By.XPATH, "//input[contains(@placeholder,'/') or @type='text']") if e.is_displayed()]
            vals = [v for v in (inicio, fim) if v]
            for el, v in zip(datas[:2], vals):
                try:
                    try:
                        atual = (el.get_attribute("value") or "").strip()
                    except Exception:
                        atual = ""
                    if atual == v:
                        continue
                    el.clear()
                    el.send_keys(v)
                    el.send_keys(Keys.TAB)
                except Exception:
                    pass
        except Exception:
            pass
    # Titulos = Ambos (REPLAY GRAVADO: label#label_wid_10 / input#wid_10 value=A).
    # wid_* pode variar entre sessoes -> fallback generico abaixo.
    try:
        marcado = False
        try:
            lab10 = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.ID, "label_wid_10")))
            try:
                lab10.click()
            except Exception:
                driver.execute_script("arguments[0].click();", lab10)
            time.sleep(0.8)
            try:
                if driver.find_element(By.ID, "wid_10").is_selected():
                    LOG.info("[FILTRO] Titulos=Ambos via #label_wid_10 (verificado)")
                    marcado = True
            except Exception:
                marcado = True
        except Exception:
            pass
        if marcado:
            take_screenshot(driver, "06b_filtros_base")
            return True
        for inp in driver.find_elements(By.XPATH, "//input[@type='radio']"):
            try:
                if not inp.is_displayed():
                    continue
                try:
                    ctx = (
                        (inp.find_element(By.XPATH, "./parent::*").text or "")
                        + " " + (inp.find_element(By.XPATH, "./following-sibling::*[1]").text or "")
                        + " " + (inp.get_attribute("value") or "")
                        + " " + (inp.find_element(By.XPATH, "./parent::label").text or "")
                    ).lower()
                except Exception:
                    try:
                        ctx = ((inp.get_attribute("value") or "") + " " + (inp.find_element(By.XPATH, "./following::*[1]").text or "")).lower()
                    except Exception:
                        continue
                if "ambos" in ctx:
                    try:
                        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", inp)
                        time.sleep(0.3)
                    except Exception:
                        pass
                    if not inp.is_selected():
                        try:
                            inp.click()
                        except Exception:
                            driver.execute_script("arguments[0].click();", inp)
                        time.sleep(0.5)
                    # verifica de verdade
                    try:
                        if inp.is_selected():
                            LOG.info("[FILTRO] Titulos=Ambos marcado (verificado)")
                            marcado = True
                            break
                    except Exception:
                        marcado = True
                        break
            except Exception:
                continue
        if not marcado:
            # fallback: clica no label/span "Ambos" via JS
            for xp in (
                "//label[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'ambos')]",
                "//span[contains(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'ambos')]",
            ):
                try:
                    for r in driver.find_elements(By.XPATH, xp):
                        try:
                            if r.is_displayed():
                                driver.execute_script("arguments[0].click();", r)
                                time.sleep(0.5)
                                LOG.info("[FILTRO] Titulos=Ambos clicado via label (fallback)")
                                marcado = True
                                break
                        except Exception:
                            continue
                    if marcado:
                        break
                except Exception:
                    continue
        if not marcado:
            LOG.info("[AVISO] Radio 'Ambos' nao confirmado — veja 06b_filtros_base.png")
    except Exception as e:
        LOG.info(f"[AVISO] Falha radio Ambos: {e}")
    take_screenshot(driver, "06b_filtros_base")
    return True


_CACHE_DESCOBERTA: list | None = None
_VISTOS_RUN: set = set()  # nomes normalizados ja vistos no modal neste run


def carregar_lista_descoberta(driver) -> list:
    """Descoberta completa no modal (auditoria manual; fora do fluxo padrao).

    O fluxo padrao usa a lista FIXA (ListaEstabelecimentos.xlsx). Esta funcao
    permanece para re-auditoria sob demanda. Sobrescreve o xlsx de conferencia.
    """
    global _VISTOS_RUN
    _VISTOS_RUN = set()
    desc = descobrir_estabelecimentos(driver)
    if desc:
        salvar_descoberta_excel(desc)
    LOG.info(f"[LISTA] {len(desc)} itens frescos do modal")
    return [{"nome": d["estabelecimento"]} for d in desc]


def filtrar_pendentes(estabelecimentos: list) -> list:
    """Rodada complementar: mantem so os ausentes na 1033 (compara nome sanitizado)."""
    dest = pasta_downloads_1033()
    tem = {p.stem.lower() for p in dest.glob("*.xlsx")}
    pend = [e for e in estabelecimentos if sanitizar_nome(e["nome"]).lower() not in tem]
    LOG.info(f"[LISTA] {len(pend)} pendente(s) de {len(estabelecimentos)} (1033 ja tem {len(tem)})")
    return pend


def ativar_dimensao_estabelecimento(driver) -> bool:
    """INICIO DO LOOP (passos 2-3): busca 'Estabelecimento' na caixa do painel
    esquerdo (#search-dimension) > clica #WAFD-1 re-localizado > verifica ativa.

    Sem dimensao ativa, o painel do meio lista convenios e a busca da unidade
    nunca acha. Robustez: reabre o modal 1x se travar. Fallback: clique direto.
    """
    def _clicar_wafd_fresco() -> bool:
        try:
            el = WebDriverWait(driver, 8).until(
                EC.element_to_be_clickable((By.ID, "WAFD-1")))
            try:
                el.click()
            except Exception:
                driver.execute_script("arguments[0].click();", el)
            return True
        except Exception as e:
            LOG.info(f"[EXT-AVISO] #WAFD-1 nao clicavel: {e}")
            return False

    def _dimensao_ativa() -> bool:
        try:
            el = driver.find_element(By.ID, "WAFD-1")
            cls = (el.get_attribute("class") or "")
            try:
                row_cls = el.find_element(By.XPATH, "./ancestor::tr[1]").get_attribute("class") or ""
            except Exception:
                row_cls = ""
            return ("active" in cls) or ("selected" in row_cls)
        except Exception:
            return False

    def _reabrir_modal() -> bool:
        try:
            clicar_por_texto(driver, 3, "Cancelar", tag="button")
            time.sleep(1.0)
            btn = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.ID, "button-open-filter")))
            try:
                btn.click()
            except Exception:
                driver.execute_script("arguments[0].click();", btn)
            LOG.info("[EXT] Modal reaberto, repetindo dimensao...")
            return True
        except Exception:
            return False

    for tentativa in (1, 2):
        # 2) Busca da dimensao no painel esquerdo (se a caixa existir)
        try:
            dim_search = WebDriverWait(driver, 3).until(
                EC.element_to_be_clickable((By.ID, "search-dimension")))
            try:
                dim_search.clear()
            except Exception:
                pass
            dim_search.send_keys("Estabelecimento")
            time.sleep(0.8)
            LOG.info("[EXT] Dimensao filtrada: 'Estabelecimento'")
        except Exception:
            pass  # caixa ausente: segue no clique direto
        # 3) Clica #WAFD-1 fresco + verifica ativa
        if _clicar_wafd_fresco():
            try:
                WebDriverWait(driver, 4).until(lambda d: _dimensao_ativa())
            except Exception:
                pass
            if _dimensao_ativa():
                LOG.info("[EXT] Dimensao Estabelecimento ATIVA (verificada)")
                try:
                    WebDriverWait(driver, 5).until(
                        lambda d: len(d.find_elements(
                            By.CSS_SELECTOR, "#table-items span.w-item-label-elipses")) > 0)
                except Exception:
                    pass
                return True
            LOG.info(f"[EXT-AVISO] #WAFD-1 clicado mas dimensao nao ativou (tentativa {tentativa})")
        take_screenshot(driver, "erro_tipo_estabelecimento")
        _reabrir_modal()
    LOG.info("[ERRO] Dimensao Estabelecimento nao ativada apos reabertura")
    return False


def descobrir_estabelecimentos(driver, timeout_seg: int = 90) -> list:
    """Abre Filtro avancado > #WAFD-1 > raspa #table-items. CAPTURA UNICA por run.

    Retorna [{'ordem','estabelecimento'}] em memoria. Chamadas repetidas
    retornam o cache sem reabrir o modal.
    """
    global _CACHE_DESCOBERTA
    if _CACHE_DESCOBERTA is not None:
        LOG.info(f"[DESC] Reusando captura unica ({len(_CACHE_DESCOBERTA)} itens, sem recapturar)")
        return _CACHE_DESCOBERTA
    LOG.info("[DESC] Captura UNICA da lista (1x por run)...")
    if not clicar_por_texto(driver, 10, "Filtro avançado", "Filtro avancado", tag="*"):
        LOG.info("[DESC-ERRO] Link 'Filtro avancado' nao encontrado")
        take_screenshot(driver, "desc_erro_filtro")
        return []
    time.sleep(2)
    # Dimensao via helper padrao (busca #search-dimension + verifica ativa)
    if not ativar_dimensao_estabelecimento(driver):
        LOG.info("[DESC-ERRO] Dimensao Estabelecimento nao ativada")
        take_screenshot(driver, "desc_erro_tipo")
        return []
    LOG.info("[DESC] Tipo Estabelecimento ativo. Raspando lista do meio...")
    take_screenshot(driver, "desc_lista_inicial")
    # Dump do HTML do modal p/ inspecao offline (responde: "qual item contem a lista?")
    try:
        OUTPUT_DIR.mkdir(exist_ok=True)
        html = driver.execute_script(
            """var m = null;
               var els = document.querySelectorAll('*');
               for (var e of els) {
                 try { if ((e.innerText || '').indexOf('Filtros selecionados') >= 0 && (e.innerText || '').indexOf('DaVita') >= 0) { m = e; break; } } catch (x) {}
               }
               return m ? m.outerHTML.slice(0, 200000) : document.documentElement.outerHTML.slice(0, 200000);""")
        with open(OUTPUT_DIR / "desc_modal.html", "w", encoding="utf-8") as f:
            f.write(html)
        LOG.info("[DESC] HTML do modal salvo em output/desc_modal.html")
    except Exception as e:
        LOG.info(f"[DESC-AVISO] Falha dump HTML: {e}")

    # Container exato do scroll (seu print: div#table-items > table > tbody > tr).
    # Itens: span.w-item-label-elipses (nome) + div.w-item-label-align[data-code] (valor).
    # Coleta em 1 chamada JS (ms, nao N lookups Selenium) — scroll rapido.
    def _coletar_nomes() -> dict:
        """Coleta spans exatos da lista do meio + data-code."""
        try:
            pares = driver.execute_script(
                "var out = [];"
                "document.querySelectorAll(\"#table-items span.w-item-label-elipses\").forEach(function(sp){"
                "  var t = (sp.textContent || '').trim().replace(/\\s+/g, ' ');"
                "  if (!t || t.length > 80) return;"
                "  var code = '';"
                "  var box = sp.closest('div.w-item-label-align');"
                "  if (box) code = box.getAttribute('data-code') || '';"
                "  out.push([t, code]);"
                "});"
                "return out;")
        except Exception:
            return {}
        achados = {}
        for t, c in (pares or []):
            if t not in vistos and t not in achados:
                achados[t] = c or ""
        return achados

    vistos: dict = {}
    sem_novos = 0
    deadline = time.time() + timeout_seg
    ultima_altura = -1
    while time.time() < deadline:
        novos = _coletar_nomes()
        for n, v in novos.items():
            vistos[n] = v
        # Rola o container exato #table-items (infinite-scroll carrega o proximo lote)
        try:
            info = driver.execute_script(
                """var c = document.getElementById('table-items');
                   if (!c) return null;
                   c.scrollTop = c.scrollTop + 800;
                   return {top: c.scrollTop, h: c.scrollHeight, c: c.clientHeight};""")
            time.sleep(0.9)
            if not info:
                break
            no_fim = info["top"] + info["c"] >= info["h"] - 10
            altura = info["top"]
        except Exception:
            break
        if altura == ultima_altura:
            sem_novos += 1
        else:
            sem_novos = 0
        ultima_altura = altura
        LOG.info(f"[DESC] coletados={len(vistos)} top={altura} sem_novos={sem_novos}")
        if no_fim and sem_novos >= 1:
            time.sleep(1.0)  # ultimo lote do infinite-scroll
            for n, v in _coletar_nomes().items():
                if n not in vistos:
                    vistos[n] = v
            break
        if sem_novos >= 4:
            break
    take_screenshot(driver, "desc_lista_final")
    # fecha o modal sem selecionar nada (volta p/ parametros limpo)
    try:
        clicar_por_texto(driver, 3, "Cancelar", tag="button")
        time.sleep(1.5)
    except Exception:
        pass
    lista = [{"ordem": i + 1, "estabelecimento": n}
             for i, n in enumerate(sorted(vistos.keys(), key=lambda k: k.lower()))]
    LOG.info(f"[DESC] Total descoberto (captura unica): {len(lista)} estabelecimentos")
    _CACHE_DESCOBERTA = lista
    return lista


def salvar_descoberta_excel(lista: list) -> Path | None:
    """Grava output/estabelecimentos_descobertos.xlsx p/ conferencia."""
    try:
        import pandas as pd
    except Exception as e:
        LOG.info(f"[DESC-ERRO] pandas indisponivel: {e}")
        return None
    OUTPUT_DIR.mkdir(exist_ok=True)
    destino = OUTPUT_DIR / "estabelecimentos_descobertos.xlsx"
    try:
        df = pd.DataFrame(lista, columns=["ordem", "estabelecimento"])
        df.to_excel(destino, index=False)
        LOG.info(f"[DESC] Excel conferencia -> {destino} ({len(df)} linhas)")
        return destino
    except Exception as e:
        LOG.info(f"[DESC-ERRO] Falha ao gravar Excel: {e}")
        return None


def selecionar_estabelecimento(driver, nome: str, timeout: int = 12) -> bool:
    """Filtro avancado: painel esq 'Estabelecimento' > painel meio pesquisa+checkbox > Selecionar.

    Otimizado 18/09: IDs diretos + waits explicitos curtos (sem sleeps fixos).
    """
    LOG.info(f"[EXT] Selecionando estabelecimento '{nome}'...")
    # Via principal gravada: #button-open-filter direto (fallback: texto)
    try:
        btn_fa = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.ID, "button-open-filter")))
        try:
            btn_fa.click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn_fa)
    except Exception:
        if not clicar_por_texto(driver, 5, "Filtro avançado", "Filtro avancado", tag="*"):
            LOG.info("[ERRO] 'Filtro avancado' nao encontrado")
            take_screenshot(driver, "erro_filtros_avancados")
            return False
    take_screenshot(driver, "07a_filtros_avancados")
    # 1) INICIO DO LOOP: dimensao Estabelecimento via busca + verificacao ativa.
    # Sem isso o painel do meio lista convenios (padrao do Tasy) e a unidade nunca acha.
    if not ativar_dimensao_estabelecimento(driver):
        return False
    take_screenshot(driver, "07a1_tipo_estabelecimento")
    # 2) SCROLL-AND-SCAN 18/09: a lista e virtualizada (so ~50 linhas no DOM).
    # Rola #table-items em passos e confere o nome a cada passo, com early-stop.
    # Match com dobra de acento/caixa; fallback contains de candidato unico.
    def _norm(s: str) -> str:
        return norm_nome(s)

    def _coletar_visiveis() -> set:
        # Otimizacao: 1 roundtrip JS (textos visiveis) em vez de N is_displayed().
        try:
            textos = driver.execute_script(
                "return Array.from(document.querySelectorAll("
                " '#table-items span.w-item-label-elipses'))"
                " .filter(function(e){ return e.offsetParent !== null; })"
                " .map(function(e){ return (e.textContent || '').trim(); });")
        except Exception:
            return set()
        return {_norm(t) for t in (textos or []) if t}

    alvo_norm = _norm(nome)
    vistos = set(_VISTOS_RUN)  # reaproveita nomes ja vistos neste run
    take_screenshot(driver, "07a2_topo_lista")
    achou = None

    # 2a) BUSCA DIGITADA primeiro (sem rolar a tela pelos outros itens).
    # Anti-stale 18/09: digita -> aguarda assentar -> re-localiza TUDO do zero.
    busca_ok = False
    try:
        # Otimizacao: localiza a caixa em 1 roundtrip JS (era ate 4 waits de 2s).
        try:
            cand = driver.execute_script(
                "var sels = [\"#table-items input[type='search']\","
                " \"#table-items input[type='text']\","
                " \"input[type='search']\"];"
                " for (var i = 0; i < sels.length; i++) {"
                "   var els = document.querySelectorAll(sels[i]);"
                "   for (var j = 0; j < els.length; j++) {"
                "     if (els[j].offsetParent !== null) return els[j];"
                "   }"
                " }"
                " var t = document.getElementById('table-items');"
                " if (t) { var p = t; for (var k = 0; k < 6 && p; k++) {"
                "   p = p.parentElement;"
                "   if (p) { var inp = p.querySelector('input');"
                "     if (inp && inp.offsetParent !== null) return inp; } } }"
                " return null;")
            search_input = None
            if cand is not None:
                try:
                    WebDriverWait(driver, 3).until(EC.element_to_be_clickable(cand))
                    search_input = cand
                except Exception:
                    search_input = None
        except Exception:
            search_input = None
        if search_input is not None:
            try:
                search_input.clear()
            except Exception:
                pass
            search_input.send_keys(nome)
            LOG.info(f"[EXT] Busca digitada: '{nome}'")
            # Aguarda a lista assentar (contagem estabiliza, teto 4s; 1 roundtrip/poll)
            anterior = -1
            estavel = 0
            t_fim = time.time() + 4
            while time.time() < t_fim:
                try:
                    n = driver.execute_script(
                        "return document.querySelectorAll("
                        " '#table-items span.w-item-label-elipses').length;")
                except Exception:
                    n = -1
                if n == anterior and n >= 0:
                    estavel += 1
                    if estavel >= 2:
                        break
                else:
                    estavel = 0
                anterior = n
                time.sleep(0.3)
            # Re-localiza do zero (elementos pos-busca, nunca os pre-busca).
            # O match precisa estar no lote ATUAL (nao no seed de runs/item anterior).
            lote = _coletar_visiveis()
            vistos.update(lote)
            if alvo_norm in lote:
                achou = alvo_norm
                busca_ok = True
                LOG.info(f"[EXT] '{nome}' achado via busca digitada")
            else:
                LOG.info(f"[EXT] Busca sem match exato, limpando p/ scroll...")
                try:
                    search_input.clear()
                    try:
                        # clear() nem sempre esvazia no Angular: garante via teclado
                        if (search_input.get_attribute("value") or "") != "":
                            search_input.send_keys(Keys.CONTROL, "a")
                            search_input.send_keys(Keys.DELETE)
                    except Exception:
                        pass
                    time.sleep(0.8)
                except Exception:
                    pass
    except Exception as e:
        LOG.info(f"[EXT-AVISO] Busca digitada indisponivel ({e}), indo ao scroll...")

    # 2b) SCROLL-AND-SCAN (fallback / lista virtualizada com ~50 linhas no DOM).
    if not busca_ok:
        try:
            driver.execute_script(
                "var c = document.getElementById('table-items'); if (c) c.scrollTop = 0;")
            time.sleep(0.3)
        except Exception:
            pass
        deadline_scan = time.time() + 25
        while time.time() < deadline_scan and achou is None:
            lote = _coletar_visiveis()
            vistos.update(lote)
            if alvo_norm in lote:  # lote atual, nao seed de item anterior
                achou = alvo_norm
                break
            try:
                info = driver.execute_script(
                    "var c = document.getElementById('table-items');"
                    " if (!c) return null;"
                    " c.scrollTop = c.scrollTop + 800;"
                    " return {top: c.scrollTop, h: c.scrollHeight, c: c.clientHeight};")
            except Exception:
                info = None
            time.sleep(0.6)
            if not info or info["top"] + info["c"] >= info["h"] - 10:
                vistos.update(_coletar_visiveis())
                break
    _VISTOS_RUN.update(vistos)
    if achou is None:
        LOG.info(f"[FALHA] '{nome}': nao localizado no filtro")
        take_screenshot(driver, "erro_estab_nao_achado")
        return False
    LOG.info(f"[EXT] '{nome}' localizado na lista")

    # 3) REPLAY GRAVADO: clique no 'div.check-element' interno da linha
    # (xpath gravado: #table-items/table/tbody/tr[N]/td/div[1]/div).
    # Re-localiza elementos FRESCOS (sem scroll — item ja esta renderizado).
    # Maquina de estados: 1 clique -> reconfere fresco -> so clica de novo se desmarcado.
    def _linha_por_nome():
        """Retorna (tr, check_el, checked) da linha do 'nome', elementos frescos."""
        try:
            spans = driver.find_elements(By.CSS_SELECTOR, "#table-items span.w-item-label-elipses")
        except Exception:
            return None, None, False
        alvo = None
        for sp in spans:
            try:
                if not sp.is_displayed():
                    continue
                if _norm(sp.text) == achou:
                    alvo = sp.find_element(By.XPATH, "./ancestor::tr[1]")
                    break
            except Exception:
                continue
        if alvo is None:
            return None, None, False
        try:
            try:
                check_el = alvo.find_element(By.CSS_SELECTOR, "div.w-item-checkbox > div.check-element")
            except Exception:
                try:
                    check_el = alvo.find_element(By.CSS_SELECTOR, "div.w-item-checkbox")
                except Exception:
                    check_el = alvo
            cls = ((alvo.get_attribute("class") or "") + " "
                   + (alvo.find_element(By.CSS_SELECTOR, "div.w-item-checkbox").get_attribute("class") or ""))
            return alvo, check_el, ("selected" in cls or "checked" in cls)
        except Exception:
            return None, None, False  # stale: trata como nao verificado

    deadline = time.time() + timeout
    marcado = False
    while time.time() < deadline and not marcado:
        tr, check_el, checked = _linha_por_nome()
        if tr is None:
            LOG.info(f"[EXT] linha '{nome}' nao encontrada, retry...")
            time.sleep(0.5)
            continue
        if checked:
            LOG.info(f"[EXT] '{nome}' ja marcado (verificado fresco)")
            marcado = True
            break
        # desmarcado -> 1 clique nativo no check-element, depois reconfere
        try:
            try:
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", check_el)
            except Exception:
                pass
            try:
                check_el.click()  # nativo, igual ao gravado
                LOG.info(f"[EXT] Clique nativo no check de '{nome}'")
            except Exception as e:
                LOG.info(f"[EXT] Nativo falhou ({e}), JS no TR...")
                try:
                    driver.execute_script("arguments[0].click();", tr)
                except Exception:
                    pass
            time.sleep(0.8)  # digest do Angular antes de reconferir
        except Exception as e:
            LOG.info(f"[EXT] passada com erro: {e}")
            time.sleep(0.5)
    if not marcado:
        LOG.info(f"[ERRO] '{nome}' nao marcado na lista do meio")
        take_screenshot(driver, "erro_estab_nao_achado")
        return False
    take_screenshot(driver, "07b_estab_marcado")
    # REPLAY GRAVADO: #submit-button (fallback: texto 'Selecionar')
    sel_ok = False
    try:
        btn_sel = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.ID, "submit-button")))
        try:
            btn_sel.click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn_sel)
        sel_ok = True
        LOG.info("[EXT] #submit-button clicado")
    except Exception:
        sel_ok = clicar_por_texto(driver, 4, "Selecionar", tag="button")
    if not sel_ok:
        LOG.info("[ERRO] Botao Selecionar nao encontrado")
        return False
    # Espera o modal fechar / Exportar liberar (em vez de sleep fixo 2s)
    try:
        WebDriverWait(driver, 4).until(
            EC.element_to_be_clickable((By.ID, "handlebar-1049356")))
    except Exception:
        time.sleep(1)
    take_screenshot(driver, "07c_apos_selecionar")
    return True


def _snapshot_downloads(download_dir: Path) -> dict:
    """Snapshot robusto: nome -> (mtime, size). Evita falso 'novo' por nome repetido."""
    snap = {}
    for p in list(download_dir.glob("*.xls")) + list(download_dir.glob("*.xlsx")):
        try:
            st = p.stat()
            snap[p.name] = (st.st_mtime, st.st_size)
        except Exception:
            continue
    return snap


def _clicar_download_nativo(driver) -> bool:
    """Trata o dialogo nativo do Tasy que trava o 2o download.

    Casos vistos em diagnostico_popups.txt:
    - #download-button 'Iniciar download' + #copy-url-button
    - 'Abrir o processo de download' + #do-not-ask-again
    Retorna True se clicou em algo (download deve iniciar em seguida).
    """
    clicou = False
    # Marca 'nao perguntar novamente' p/ nao reexibir no proximo item
    try:
        for cb in driver.find_elements(By.ID, "do-not-ask-again"):
            try:
                if cb.is_displayed() and not cb.is_selected():
                    cb.click()
                    LOG.info("[DOWN] Checkbox 'nao perguntar' marcado")
            except Exception:
                pass
    except Exception:
        pass
    # Via principal: #download-button
    try:
        btn = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.ID, "download-button")))
        try:
            btn.click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn)
        LOG.info("[DOWN] 'Iniciar download' clicado")
        return True
    except Exception:
        pass
    # Fallbacks por texto (curtos, sem travar o fluxo feliz)
    for txt in ("Iniciar download", "Abrir o processo de download"):
        try:
            els = driver.find_elements(By.XPATH,
                f"//button[contains(normalize-space(translate(.,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')),'{txt.lower()}')]")
            for el in els:
                try:
                    if el.is_displayed() and el.is_enabled():
                        try:
                            el.click()
                        except Exception:
                            driver.execute_script("arguments[0].click();", el)
                        LOG.info(f"[DOWN] '{txt}' clicado (fallback)")
                        clicou = True
                        break
                except Exception:
                    continue
            if clicou:
                break
        except Exception:
            continue
    return clicou


def solicitar_xlsx_e_baixar(driver, download_dir: Path, timeout: int = 30) -> Path | None:
    """REPLAY 18/09 + fix 19/09: Exportar XLS > Continuar > [Iniciar download] > *.xls."""
    # Limpa parciais orfaos da tentativa/item anterior (senao o wait trava a toa)
    for p in list(download_dir.glob("*.crdownload")):
        try:
            # So apaga se mais velho que 5s (evita matar download recem-iniciado)
            if time.time() - p.stat().st_mtime > 5:
                p.unlink()
        except Exception:
            pass
    antes = _snapshot_downloads(download_dir)
    # 1) Exportar XLS direto (gravado 18/09, 3x seguidas)
    exp_ok = False
    try:
        btn_exp = WebDriverWait(driver, 6).until(
            EC.element_to_be_clickable((By.ID, "handlebar-1049356")))
        try:
            btn_exp.click()
        except Exception:
            driver.execute_script("arguments[0].click();", btn_exp)
        exp_ok = True
        LOG.info("[DOWN] Exportar XLS #handlebar-1049356 clicado")
    except Exception:
        exp_ok = clicar_por_texto(driver, 5, "Exportar XLS", tag="*")
    if not exp_ok:
        LOG.info("[ERRO] Botao Exportar XLS nao encontrado")
        take_screenshot(driver, "erro_exportar_xls")
        return None
    take_screenshot(driver, "08a_pos_exportar")
    # 2) Continuar no ngdialog (XLS ja e padrao — sem dropdown; o wait cobre o delay)
    if not clicar_por_texto(driver, 6, "Continuar", tag="button"):
        LOG.info("[ERRO] Botao Continuar nao encontrado")
        take_screenshot(driver, "erro_continuar")
        return None
    # 2.5) FIX 19/09: dialogo nativo 'Iniciar download' (causa raiz do 2o item falhar).
    # Espera curta com early-exit: se nao aparecer, segue (fluxo feliz inalterado).
    time.sleep(1.0)
    try:
        _clicar_download_nativo(driver)
    except Exception:
        pass
    LOG.info("[DOWN] Aguardando download do XLS...")
    deadline = time.time() + timeout
    ultima_checagem_driver = 0.0  # is_driver_alive throttled (roundtrip caro)
    ultimo_log = 0.0
    while time.time() < deadline:
        if time.time() - ultima_checagem_driver >= 3:
            ultima_checagem_driver = time.time()
            try:
                if not is_driver_alive(driver):
                    break
            except Exception:
                break
        # 2a) Se o dialogo nativo abriu com atraso, clica (so 1x por passada)
        try:
            if driver.find_elements(By.ID, "download-button"):
                _clicar_download_nativo(driver)
        except Exception:
            pass
        try:
            cr = list(download_dir.glob("*.crdownload"))
            cands = sorted(
                list(download_dir.glob("*.xls")) + list(download_dir.glob("*.xlsx")),
                key=lambda p: p.stat().st_mtime, reverse=True)
            novos = []
            for c in cands:
                try:
                    st = c.stat()
                    key = (st.st_mtime, st.st_size)
                    # Novo se: nome inedito OU mesmo nome mas mtime/size mudou (Edge reusa nome)
                    if c.name not in antes or antes[c.name] != key:
                        # Ignora arquivo ainda crescendo via .crdownload correspondente
                        novos.append(c)
                except Exception:
                    continue
            if novos and not cr:
                t1 = novos[0].stat().st_size
                time.sleep(0.5)
                if novos[0].stat().st_size == t1:
                    LOG.info(f"[DOWN] Arquivo pronto: {novos[0].name}")
                    return novos[0]
            if time.time() - ultimo_log >= 5:
                ultimo_log = time.time()
                LOG.info(f"[DOWN] ... aguardando ({len(cands)} xls, {len(cr)} parciais)")
        except Exception:
            pass
        time.sleep(0.4)
    LOG.info("[ERRO] Timeout aguardando XLS")
    take_screenshot(driver, "erro_download_timeout")
    return None


def limpar_estabelecimento(driver, timeout: int = 6) -> bool:
    """REPLAY 18/09: clica no X da caixa inferior (div.w-token-clear em #checkout-content)."""
    try:
        x_btn = WebDriverWait(driver, timeout).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#checkout-content div.w-token-clear")))
        try:
            x_btn.click()
        except Exception:
            driver.execute_script("arguments[0].click();", x_btn)
        LOG.info("[EXT] Estabelecimento removido via X (w-token-clear)")
        try:
            WebDriverWait(driver, 3).until_not(
                EC.presence_of_element_located((By.CSS_SELECTOR, "#checkout-content div.w-token-clear")))
        except Exception:
            time.sleep(0.5)
        return True
    except Exception as e:
        LOG.info(f"[AVISO] X de limpeza nao clicado: {e}")
        take_screenshot(driver, "erro_limpar_estab")
        return False


def validar_e_converter_tsv(origem: Path, nome_estab: str) -> tuple[str, Path | None]:
    """Validacao + conversao em LEITURA UNICA do disco (otimizacao 18/09).

    O .xls cru do Tasy e TSV. Retorna ('ok'|'vazio'|'invalido', xlsx_final|None).
    'ok': cabecalho + dados -> grava XLSX real na 1033 (sem alerta do Excel).
    'vazio': so cabecalho (sem dados no periodo) -> grava XLSX so com cabecalho.
    'invalido': sem cabecalho/truncado -> None (chamador apaga e repete).
    """
    import io

    import pandas as pd

    try:
        if not origem.exists() or origem.stat().st_size < 10:
            return ("invalido", None)
        texto = decodificar_bytes(origem.read_bytes())
    except Exception as e:
        LOG.info(f"[VALID] Falha ao ler {origem.name}: {e} -> invalido")
        return ("invalido", None)
    if "Location Estab Conta" not in texto[:2000] or "\t" not in texto[:2000]:
        LOG.info(f"[VALID] {origem.name}: cabecalho TSV ausente -> invalido")
        return ("invalido", None)
    try:
        df = pd.read_csv(io.StringIO(texto), sep="\t", dtype=str, engine="python")
    except Exception as e:
        LOG.info(f"[VALID] {origem.name}: parse TSV falhou ({e}) -> invalido")
        return ("invalido", None)
    status = "vazio" if len(df) == 0 else "ok"
    LOG.info(f"[VALID] {origem.name}: {len(df)} linha(s) -> {status}")

    destino_dir = pasta_downloads_1033()
    base = sanitizar_nome(nome_estab)
    destino = destino_dir / f"{base}.xlsx"
    for velho in (destino_dir / f"{base}.xls", destino):
        try:
            if velho.exists():
                velho.unlink()
        except Exception:
            pass
    try:
        df.to_excel(destino, index=False)
        LOG.info(f"[ARQ] Convertido -> {destino.name} ({len(df)} linha(s))")
        try:
            origem.unlink()
        except Exception:
            pass
        return (status, destino)
    except Exception as e:
        LOG.info(f"[ARQ-ERRO] Conversao TSV->XLSX falhou ({origem.name}): {e}")
        return ("invalido", None)


def baixar_com_retry(driver, download_dir: Path, nome_estab: str, max_tent: int = 3,
                     timeout: int = 30) -> tuple[str, Path | None]:
    """Exportar XLS > Continuar com ate max_tent tentativas.

    Retorna ('ok'|'vazio'|'falha', caminho_xlsx_final|None). Parciais invalidos
    sao apagados (Downloads e 1033) antes de repetir. 'vazio' nao repete.
    """
    destino_dir = pasta_downloads_1033()
    base = sanitizar_nome(nome_estab)
    for tentativa in range(1, max_tent + 1):
        if tentativa > 1:
            LOG.info(f"[RETRY] {nome_estab}: tentativa {tentativa}/{max_tent}")
            # Limpa parciais travados (.crdownload) da tentativa anterior:
            # senao o proximo wait os enxerga e espera ate o timeout a toa.
            for p in list(download_dir.glob("*.crdownload")):
                try:
                    p.unlink()
                except Exception:
                    pass
            time.sleep(1)
        baixado = solicitar_xlsx_e_baixar(driver, download_dir, timeout=timeout)
        if baixado is None:
            LOG.info(f"[RETRY] {nome_estab}: sem arquivo (tentativa {tentativa})")
            continue
        status, final = validar_e_converter_tsv(baixado, nome_estab)
        if status == "invalido":
            for p in (baixado, destino_dir / f"{base}.xls", destino_dir / f"{base}.xlsx"):
                try:
                    if p.exists():
                        p.unlink()
                except Exception:
                    pass
            LOG.info(f"[RETRY] {nome_estab}: invalido apagado (tentativa {tentativa})")
            continue
        return (status, final)
    return ("falha", None)


def read_current_url(driver) -> str:
    try:
        return driver.current_url or ""
    except (WebDriverException, OSError, ConnectionError):
        return ""


def main() -> None:
    global _SHOTS_SUCESSO, _VISTOS_RUN
    params = load_params()
    tasy = params["tasy"]
    auto = params["automacao"]
    _SHOTS_SUCESSO = bool(auto.get("fotos_sucesso", False))
    if not _SHOTS_SUCESSO:
        LOG.info("[CFG] Screenshots de sucesso DESLIGADOS (otimizacao; erros ainda geram PNG)")

    url = tasy["url"].strip()
    usuario = tasy["usuario"].strip()
    senha = tasy["senha"].strip()

    if not all([url, usuario, senha]):
        raise SystemExit("Preencha url, usuario e senha em config.json")

    dialog_handler = NativeDialogHandler()
    driver = make_driver(auto["timeout_segundos"])

    try:
        LOG.info("[1/4] Abrindo sistema...")
        driver.get(url)
        WebDriverWait(driver, auto["timeout_segundos"]).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
        time.sleep(1)
        take_screenshot(driver, "01_pagina_inicial")

        user_field = find_element(
            driver,
            auto["timeout_segundos"],
            (By.ID, "username"),
            (By.NAME, "username"),
            (By.CSS_SELECTOR, "input[type='text']"),
            (By.CSS_SELECTOR, "input[type='email']"),
            (By.XPATH, "//input[contains(@id,'user')]"),
        )
        password_field = find_element(
            driver,
            auto["timeout_segundos"],
            (By.ID, "password"),
            (By.NAME, "password"),
            (By.CSS_SELECTOR, "input[type='password']"),
            (By.XPATH, "//input[contains(@id,'sen') or contains(@id,'pass')]"),
        )

        if not user_field or not password_field:
            take_screenshot(driver, "erro_campos_login_nao_encontrados")
            raise SystemExit("Campos de usuario/senha nao encontrados na pagina.")

        LOG.info("[2/4] Preenchendo login...")
        user_field.clear()
        user_field.send_keys(usuario)
        password_field.clear()
        password_field.send_keys(senha)
        take_screenshot(driver, "02_login_preenchido")

        dialog_handler.start(timeout=60)
        LOG.info("[3/4] Enviando login (aguardando certificado)...")
        driver.execute_script("arguments[0].form.submit();", password_field)

        logado = False
        browser_fechado = False
        max_attempts = 30
        for attempt in range(max_attempts):
            time.sleep(1.5)
            # Se o usuario fechou o navegador, encerra imediatamente
            if not is_driver_alive(driver):
                LOG.info("[ENCERRADO] Janela do navegador fechada pelo usuario.")
                browser_fechado = True
                break
            try:
                handles = driver.window_handles
                if len(handles) > 1:
                    driver.switch_to.window(handles[-1])
                    LOG.info(f"[INFO] Nova aba detectada: {handles[-1]}")
                # Timeouts curtos (1s) — nao bloqueiam o loop
                click_ok_in_popup(driver, 1)
                close_recorded_dialog(driver, 1)
                handle_user_selection(driver, 1)
            except Exception:
                pass
            try:
                url_atual = read_current_url(driver)
                if url_atual and "login" not in url_atual.lower() and url_atual != url:
                    logado = True
                    break
            except (WebDriverException, OSError, ConnectionError):
                # Sessao caiu junto com o navegador
                if not is_driver_alive(driver):
                    LOG.info("[ENCERRADO] Sessao perdida (navegador fechado).")
                    browser_fechado = True
                    break
                continue
            LOG.info(f"    ... aguardando ({attempt + 1}/{max_attempts})")

        # Certificado ja foi tratado ou login concluiu -> para a vigia na hora
        dialog_handler.stop()

        if browser_fechado:
            LOG.info("[FIM] Encerrado pelo usuario, sem screenshots finais.")
            return

        if logado:
            LOG.info("LOGIN APARENTEMENTE OK")
            try:
                LOG.info(f"URL atual: {driver.current_url}")
            except Exception:
                pass
        else:
            LOG.info("ATENCAO: pode ainda estar na tela de login ou popup pendente")

        try:
            if is_driver_alive(driver):
                handles = driver.window_handles
                if len(handles) > 1:
                    driver.switch_to.window(handles[-1])
        except Exception:
            pass

        if is_driver_alive(driver):
            LOG.info("[3.5/4] Fechando popups pos-login (max 8s, sai antes se limpar)...")
            take_screenshot(driver, "03a_antes_popup")
            try:
                diagnosticar_popups(driver, "ANTES")
                n_popup = fechar_popups_pos_login(driver, timeout_total=8, per_wait=0.5)
                LOG.info(f"[INFO] Popups fechados: {n_popup}")
                diagnosticar_popups(driver, "DEPOIS")
            except Exception as e:
                LOG.info(f"[AVISO] Falha no fechador generico: {e}")
            take_screenshot(driver, "03b_apos_popup")
            take_screenshot(driver, "03_pos_login")
            time.sleep(1)
            take_screenshot(driver, "04_final")

        # ── FLUXO 1033 (passos 1-13 do roteiro) ──
        if not is_driver_alive(driver):
            LOG.info("[FIM] Navegador fechado antes do 1033.")
            return
        extracao_cfg = params.get("extracao", {})
        limite_teste = int(extracao_cfg.get("limite_teste", 0))
        pular_existentes = bool(extracao_cfg.get("pular_existentes", False))
        download_dir = Path.home() / "Downloads"

        # Periodo GLOBAL vindo do config.json (mesmo range do Intus).
        # Carregado ANTES de decidir limpar a pasta: o marcador de periodo
        # define se a rodada RETOMA (mesmo periodo) ou RECOMECA (mudou).
        data_inicio, data_fim = carregar_periodo()
        if not data_inicio or not data_fim:
            LOG.info("[ERRO] Periodo ausente em config.json (data_inicial/data_final)")
            take_screenshot(driver, "erro_periodo_global")
            return
        LOG.info(f"[CFG] Periodo global: {data_inicio} a {data_fim}")

        # pular_existentes so retoma se a pasta for do MESMO periodo; caso
        # contrario limpa e faz rodada cheia (evita pular unidade com dado velho).
        limpar, mesmo_periodo, marcador = planejar_rodada_1033(
            pular_existentes, data_inicio, data_fim
        )
        pasta1033 = pasta_downloads_1033(limpar=limpar)
        if limpar:
            gravar_marcador_periodo(data_inicio, data_fim)
        LOG.info(
            f"[CFG] Pasta 1033: {pasta1033} | limite_teste={limite_teste} | "
            f"pular_existentes={pular_existentes} | marcador={marcador or 'ausente'} | "
            f"mesmo_periodo={mesmo_periodo} | limpar={limpar}"
        )

        if not navegar_ate_relatorio_1033(driver, timeout=20):
            LOG.info("[FIM] Falha na navegacao ate o 1033. Veja screenshots 05*.")
            take_screenshot(driver, "erro_fluxo_1033")
            return

        preencher_datas_e_titulos(driver, data_inicio, data_fim)

        # Lista FIXA (ListaEstabelecimentos.xlsx, mantida pelo usuario);
        # loop baixa 1 XLSX por item. Auditoria fixa x modal sai no fim do run.
        _VISTOS_RUN = set()
        estabelecimentos = carregar_estabelecimentos()
        if not estabelecimentos:
            LOG.info("[FIM] Lista vazia. Confira ListaEstabelecimentos.xlsx")
            return
        if pular_existentes and mesmo_periodo:
            estabelecimentos = filtrar_pendentes(estabelecimentos)
            if not estabelecimentos:
                LOG.info("[FIM] Nada pendente — 1033 ja completa para o periodo.")
                return
        if limite_teste and limite_teste > 0:
            estabelecimentos = estabelecimentos[:limite_teste]
            LOG.info(f"[MODO TESTE] Executando apenas {len(estabelecimentos)} estabelecimento(s). "
                  f"Para rodar todos, ajuste extracao.limite_teste=0 em config.json")

        ok_count = fail = vazios = 0
        for idx, est in enumerate(estabelecimentos, 1):
            if not is_driver_alive(driver):
                LOG.info("[ENCERRADO] Navegador fechado durante o loop.")
                break
            LOG.info(f"\n===== [{idx}/{len(estabelecimentos)}] {est['nome']} "
                  f"({data_inicio} a {data_fim}) =====")
            try:
                if not selecionar_estabelecimento(driver, est["nome"]):
                    LOG.info(f"[FALHA] {est['nome']}: nao selecionou")
                    fail += 1
                    continue
                status, final = baixar_com_retry(driver, download_dir, est["nome"], max_tent=3)
                if status == "falha":
                    LOG.info(f"[FALHA] {est['nome']}: sem download apos 3 tentativas")
                    fail += 1
                elif status == "vazio":
                    LOG.info(f"[VAZIO] {est['nome']}: sem dados no periodo (aceito)")
                    vazios += 1
                    take_screenshot(driver, f"09_vazio_{sanitizar_nome(est['nome'])[:30]}")
                else:
                    LOG.info(f"[OK] {est['nome']}: {final.name}")
                    ok_count += 1
                    take_screenshot(driver, f"09_ok_{sanitizar_nome(est['nome'])[:30]}")
            except Exception as e:
                LOG.info(f"[FALHA] {est['nome']}: {e}")
                take_screenshot(driver, "erro_estabelecimento")
                fail += 1
            finally:
                # REPLAY 18/09 + fix 19/09: limpa o X p/ o proximo item; se falhar,
                # o proximo selecionar empilharia 2 filtros (causa de download invalido).
                if idx < len(estabelecimentos) and is_driver_alive(driver):
                    try:
                        if not limpar_estabelecimento(driver):
                            LOG.info(f"[AVISO] {est['nome']}: token nao limpou — proximo pode empilhar filtro")
                    except Exception:
                        pass
            intervalo = int(auto.get("intervalo_entre_coletas_segundos", 2) or 0)
            if intervalo < 2:
                intervalo = 2  # minimo p/ dialogo nativo fechar (evita corrida no 2o item)
            time.sleep(intervalo)
        LOG.info(f"\n[4/4] FLUXO 1033 CONCLUIDO — ok={ok_count} vazios={vazios} falhas={fail} pasta={pasta1033}")
        # [5/4] Consolidacao automatica no mesmo fluxo (consolidar_ec.py).
        LOG.info("\n[5/5] Consolidando Parquet...")
        try:
            from consolidar_ec import consolidar as consolidar_ec
            destino_ec = consolidar_ec()
            if destino_ec is not None:
                LOG.info(f"[5/5] CONSOLIDADO: {destino_ec}")
            else:
                LOG.info("[5/5-AVISO] Nada consolidado (rode consolidar_ec.py manual se preciso)")
        except Exception as e:
            LOG.info(f"[5/5-AVISO] Consolidacao automatica falhou: {e} (rode consolidar_ec.py manual)")
    finally:
        try:
            dialog_handler.stop()
        except Exception:
            pass
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    main()
