"""Bot para ler odds de temperatura em Seul no Polymarket.

O script procura mercados de temperatura no Polymarket com base na data
configurada via day_offset (0 para hoje, 1 para amanhã, etc.).
Para cada mercado encontrado mostra os preços de YES/NO e tenta
extrair o valor da temperatura da pergunta.

Executar diretamente:

    python bot_temperatura_YES_Kelly_lowest.py

"""

import os
from dotenv import load_dotenv
import json
import time
import datetime
import math
import requests
try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

# Importar ApiCreds para usar as chaves API
from py_clob_client_v2 import ClobClient, ApiCreds, OrderArgs, OrderType, PartialCreateOrderOptions, Side, BalanceAllowanceParams, AssetType

# ==========================================
# CONFIGURAÇÃO DO UTILIZADOR
# ==========================================

# carregar ficheiro keys.env que está na mesma pasta deste script
base_dir = os.path.dirname(__file__)
load_dotenv(os.path.join(base_dir, "keys.env"))
load_dotenv(os.path.join(os.path.dirname(base_dir), "keys.env"))

FUNDER_ADDRESS = os.getenv("FUNDER_ADDRESS") # For proxy wallets (a key publica do polymarket - a que aparece visivel no site)

PRIVATE_KEY = os.getenv("PRIVATE_KEY_POLY")
DEBUG_MODE = False

# chain_id used by Polymarket CLOB (Polygon mainnet)
CHAIN_ID = 137

# Signature types:
# 0 = EOA (MetaMask, hardware wallet)
# 1 = Email/Magic wallet
# 2 = Browser wallet proxy
SIGNATURE_TYPE = 1

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHATID = os.getenv("TELEGRAM_CHATID")


def enviar_mensagem_telegram(mensagem: str):
    """Envia uma mensagem de notificação para o Telegram se as credenciais existirem."""
    if not TELEGRAM_TOKEN or not TELEGRAM_CHATID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHATID,
        "text": mensagem,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        requests.post(url, json=payload, timeout=5)
    except Exception as e:
        print(f"[!] Erro ao enviar mensagem Telegram: {e}")


if PRIVATE_KEY and FUNDER_ADDRESS:
    print("Chaves carregadas com sucesso.")
else:
    print("AVISO: Algumas chaves estão em falta no ficheiro keys.env")


# ==========================================
# UTILITÁRIOS DE POLYMARKET
# ==========================================

def _format_date(dt: datetime.date) -> str:
    """Retorna uma string como 'February 27' para a data fornecida."""
    mes_extenso = dt.strftime("%B")
    dia = dt.day
    return f"{mes_extenso} {dia}"


def _today_lisbon() -> datetime.date:
    """Retorna a data atual no fuso horário de Lisboa."""
    if ZoneInfo is not None:
        return datetime.datetime.now(ZoneInfo("Europe/Lisbon")).date()
    # Fallback para ambientes sem suporte a zoneinfo/tzdata.
    return datetime.datetime.utcnow().date()


def buscar_eventos(query: str = None, limit: int = 200):
    """Faz uma chamada genérica à API de eventos do Polymarket.

    O parâmetro *query* é passado como o campo `q` da query string.
    """
    url = "https://gamma-api.polymarket.com/events"
    params = {"limit": limit}
    if query:
        params["q"] = query
    resp = requests.get(url, params=params)
    resp.raise_for_status()
    return resp.json()


def encontrar_mercados_temperatura(loc_config: dict):
    """Procura os mercados configurados para a data alvo.

    A função devolve a lista de objetos `market` tal como chegam da API.
    Utiliza as keywords e slug_base definidos no JSON de configuração.
    """
    day_offset = loc_config.get("day_offset", 0)
    target = _today_lisbon() + datetime.timedelta(days=day_offset)
    target_str = _format_date(target)
    keywords = loc_config.get("keywords", [])
    name = loc_config.get("name", "Desconhecido")
    slug_base = loc_config.get("slug_base", "")

    print(f"A procurar mercados de temperatura para {target_str} em {name}...")

    # Tenta uma busca genérica por palavras-chave
    candidatos = []
    
    # Se existirem keywords, procura individualmente ou combina
    for q in keywords:
        try:
            eventos = buscar_eventos(query=q, limit=500)
        except Exception as e:
            print(f"Erro ao consultar API de eventos para keyword '{q}': {e}")
            continue

        for ev in eventos:
            for m in ev.get("markets", []):
                quest = m.get("question", "")
                if target_str in quest and name in quest:
                    candidatos.append(m)

    # Também tenta directly pelo slug do evento
    if slug_base:
        slug = f"{slug_base}-{target_str.lower().replace(' ', '-')}-{target.year}"
        try:
            # Note: buscar_eventos não faz slug; usamos request manual aqui
            resp = requests.get("https://gamma-api.polymarket.com/events", params={"slug": slug})
            resp.raise_for_status()
            evs = resp.json()
            for ev in evs:
                for m in ev.get("markets", []):
                    candidatos.append(m)
        except Exception:
            # falha a procurar slug não é fatal
            pass

    # Remover duplicados por id
    unique = {m["id"]: m for m in candidatos}.values()
    if not unique:
        print(f"Nenhum mercado encontrado ainda para {target_str} em {name}.")
        return []

    print(f"   {len(unique)} mercados encontrados para {name}")
    return list(unique)


def extrair_intervalo_temperatura(question: str) -> tuple[float, float] | None:
    """Tenta extrair o intervalo de temperatura [a, b] da pergunta do mercado.

    Exemplos Polymarket:
      "Will the lowest temperature in Seoul be 6°C or below on March 1?" -> (-inf, 6.999)
      "Will the lowest temperature in Seoul be 7°C on March 1?" -> (7.0, 7.999)
      "Will the lowest temperature in Seoul be 14°C or higher on March 1?" -> (14.0, inf)
    """
    import re
    if not question:
        return None
        
    # "... 6°C or below ..."
    m_low = re.search(r"(-?\d+(?:\.\d+)?)[^\d-]*(?:or below|below|less than|lower than)", question, re.IGNORECASE)
    if m_low:
        # No Polymarket "6°C or below" normalmente resolve YES se < 7.0 (ou seja até 6.99)
        # Por segurança matemática assumimos o target exato que a exchange usa, mas aqui vamos
        # assumir que "6°C or below" cobre todos os valores <= 6.999
        val = float(m_low.group(1))
        # Ajuste de limite superior (6 ou menos inclui os 6.x)
        return float('-inf'), val + 0.999

    # "... 14°C or higher ..."
    m_high = re.search(r"(-?\d+(?:\.\d+)?)[^\d-]*(?:or higher|at least|greater than|above)", question, re.IGNORECASE)
    if m_high:
        val = float(m_high.group(1))
        return val, float('inf')

    # "... be 7°C ..." (o "be X°C" no Polymarket é normalmente uma bucket [X.0, X.99])
    m_exact = re.search(r"be (-?\d+(?:\.\d+)?)[^\d-]*C", question, re.IGNORECASE)
    if m_exact:
        val = float(m_exact.group(1))
        return val, val + 0.999  # e.g., 7.0 to 7.999
        
    return None


def buscar_temperatura_wunderground(url: str, target_date: datetime.date) -> float | None:
    """Obtém a temperatura mínima (Low Temp) do dia no wunderground usando Playwright."""
    from playwright.sync_api import sync_playwright
    import re
    # Formata a data para a URL (ex: 2026-6-2) sem padding
    date_str = f"{target_date.year}-{target_date.month}-{target_date.day}"
    full_url = f"{url}/date/{date_str}"
    print(f"[*] A consultar Wunderground: {full_url}")
    
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(full_url, timeout=30000)
            page.wait_for_selector('text=Low Temp', timeout=15000)
            html = page.content()
            browser.close()
            
            m = re.search(r'(?i)Low Temp.*?(\d+(?:\.\d+)?)', html)
            if m:
                return float(m.group(1))
    except Exception as e:
        print(f"[!] Erro ao obter dados do Wunderground: {e}")
    return None


def obter_precos_mercado(market_id: str):
    """Consulta a API `/markets/{id}` para obter preços e outcomes."""
    url = f"https://gamma-api.polymarket.com/markets/{market_id}"
    resp = requests.get(url)
    resp.raise_for_status()
    data = resp.json()
    outcomes = json.loads(data.get("outcomes") or "[]")
    prices = json.loads(data.get("outcomePrices") or "[]")
    return outcomes, prices, data


def carregar_config():
    import json
    import os
    config_path = os.path.join(os.path.dirname(__file__), "markets_YES_lowest.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"Erro ao carregar markets.json: {e}")
        return None


def obter_odds_temperaturas(loc_config: dict):
    """Retorna uma lista de dicionários com as odds de cada mercado."""
    mercados = encontrar_mercados_temperatura(loc_config)
    results = []

    wunderground_url = loc_config.get("wunderground_url")
    unit = loc_config.get("unit", "C")
    
    temp_min = None
    day_offset = loc_config.get("day_offset", 0)
    target_date = _today_lisbon() + datetime.timedelta(days=day_offset)
    
    if wunderground_url:
        temp_min = buscar_temperatura_wunderground(wunderground_url, target_date)

    for m in mercados:
        q = m.get("question", "")
        m_id = m.get("id")
        outcomes, prices, raw = obter_precos_mercado(m_id)
        yes_idx = next((i for i, o in enumerate(outcomes) if o.lower() == "yes"), 0)
        no_idx = next((i for i, o in enumerate(outcomes) if o.lower() == "no"), 1)
        yes_price = float(prices[yes_idx]) if yes_idx < len(prices) else None
        no_price = float(prices[no_idx]) if no_idx < len(prices) else None
        temp_interval = extrair_intervalo_temperatura(q)
        fair_value = None
        edge = None
        
        is_excluded = False
        if temp_interval and temp_min is not None:
            a, b = temp_interval
            if a <= temp_min <= b:
                fair_value = 1.0
            else:
                fair_value = 0.0
                
            if yes_price is not None:
                edge = fair_value - yes_price

        results.append({
            "market_id": m_id,
            "question": q,
            "temperature_interval": temp_interval,
            "fair_value": fair_value,
            "edge": edge,
            "yes_price": yes_price,
            "no_price": no_price,
            "outcomes": outcomes,
            "raw_data": raw,
            "location": loc_config.get("name"),
            "wunderground_min_temp": temp_min,
            "is_excluded": is_excluded,
        })
    return results


def processar_locais_e_obter_apostas(target_location=None, target_day_offset=None):
    config = carregar_config()
    if not config:
        print("Configuração não encontrada.")
        return [], ""
        
    bankroll_usd = config.get("bankroll_usd", 100.0)
    kelly_multiplier = config.get("kelly_fraction_multiplier", 0.5)
    max_exposure = config.get("max_exposure_per_bet_usd", 15.0)
    limit_margin = config.get("limit_order_margin", 0.01)
    
    apostas_recomendadas = []
    forecasts_info = ""
    
    locais_alvo = []
    todas_locs = config.get("locations", [])
    if target_location:
        candidatos = [l for l in todas_locs if l.get('name', '').lower() == target_location.lower()]
        if target_day_offset is not None:
            matches_exatos = [l for l in candidatos if l.get('day_offset') == target_day_offset]
            if matches_exatos:
                locais_alvo = matches_exatos
            elif candidatos:
                template = candidatos[0].copy()
                template['day_offset'] = target_day_offset
                template['enabled'] = True 
                print(f"[*] AVISO: day_offset {target_day_offset} não configurado para {target_location}.")
                locais_alvo = [template]
        else:
            locais_alvo = candidatos
    else:
        locais_alvo = todas_locs

    for loc in locais_alvo:
        name = loc.get('name', 'Desconhecido')
        day_offset = loc.get('day_offset', 0)
        
        if not loc.get('enabled', True) and not target_location:
            print(f"\n[–] {name} está desativado (enabled=false), a saltar...")
            continue
        
        unit = loc.get('unit', 'C')
        target_label = (_today_lisbon() + datetime.timedelta(days=day_offset)).strftime('%Y-%m-%d')
        
        print(f"\n==============================================")
        print(f"[*] Processando {name} (Unidade: deg{unit}, offset={day_offset}, alvo={target_label})")
        print(f"==============================================")
        
        odds_list = obter_odds_temperaturas(loc)
        if not odds_list:
            continue

        first_min = odds_list[0].get('wunderground_min_temp')
        if first_min is not None:
            print(f"\n[*] Wunderground temp para {name}:")
            print(f"  mínimo registado = {first_min}°{unit}")
            forecasts_info += f"\n🌤 {name} mínimo atual: <b>{first_min}°{unit}</b>"

        print(f"\n[*] Odds por mercado, Fair Value (YES) e Kelly Criterion:")
        for item in odds_list:
            intervalo = item.get('temperature_interval')
            interval_str = f"[{intervalo[0]}, {intervalo[1]}]" if intervalo else "N/A"
            print(f"- ID {item['market_id']} (Intervalo: {interval_str}): {item['question']}")
            print(f"    YES = {item['yes_price']}, NO = {item['no_price']}")
            
            fair_value = item.get('fair_value') # YES
            edge = item.get('edge')             # YES
            yes_price = item.get('yes_price')
            
            if fair_value is not None:
                print(f"    Fair Value Calculado (YES) = {fair_value:.1%} ({fair_value:.4f})")
                
                if edge is not None:
                    print(f"    Edge (Vantagem YES) = {edge*100:.1f} pp")
                    
                if yes_price is not None and 0 < yes_price < 1 and fair_value > 0:
                    b = (1.0 / yes_price) - 1.0
                    p = fair_value
                    q = 1.0 - p
                    f_star = (p * b - q) / b if b > 0 else 0.0
                    
                    if f_star > 0:
                        fraction = f_star * kelly_multiplier
                        suggested_bet = min(fraction * bankroll_usd, max_exposure)
                        if suggested_bet >= 1.0:
                            item['suggested_bet'] = suggested_bet
                            item['limit_margin'] = limit_margin
                            apostas_recomendadas.append(item)
                            print(f"    [!] Kelly Fraction (full) = {f_star*100:.2f}% | Multiplicador = {kelly_multiplier}x")
                            print(f"    [+] Aposta Sugerida = ${suggested_bet:.2f} (Bankroll: ${bankroll_usd})")
                        else:
                            if suggested_bet > 0:
                                print(f"    [i] Aposta sugerida (${suggested_bet:.2f}) abaixo do mínimo de $1.00, ignorando.")
            print()
            
    return apostas_recomendadas, forecasts_info


def apostar_no_mercado(item: dict, amount_usd: float = 2.0):
    """Efetua uma ordem de compra no outcome YES do mercado fornecido."""
    if not item:
        print("Nada para apostar: o item é None.")
        return

    if not PRIVATE_KEY or not FUNDER_ADDRESS:
        print("AVISO: não existem chaves para enviar ordem CLOB.")
        return

    fair_value = item.get('fair_value')
    edge = item.get('edge')
    
    details = ""
    if fair_value is not None:
        details += f"\n🎯 <b>Fair Value (YES):</b> {fair_value:.1%} ({fair_value:.4f})"
    if edge is not None:
        edge_pp = edge * 100
        if edge_pp > 2.0:
            details += f"\n🚨🚨🚨 <b>EDGE ELEVADO:</b> <b>{edge_pp:.1f} pp</b> 🚨🚨🚨"
        else:
            details += f"\n📈 <b>Edge YES:</b> {edge_pp:.1f} pp"

    msg_init = f"💸 A tentar apostar <b>${amount_usd:.2f}</b> no mercado <code>{item['market_id']}</code> ({item['question']}) (YES)...{details}"
    import re
    cleaned_print = msg_init.replace('<b>', '').replace('</b>', '').replace('<code>', '').replace('</code>', '')
    cleaned_print = re.sub(r'[^\x00-\x7F]+', '', cleaned_print)
    print(f"\n{cleaned_print}")
    enviar_mensagem_telegram(msg_init)

    client = ClobClient(
        host="https://clob.polymarket.com",
        key=PRIVATE_KEY,
        chain_id=CHAIN_ID,
        signature_type=SIGNATURE_TYPE,
        funder=FUNDER_ADDRESS
    )

    creds = client.create_or_derive_api_key()
    client = ClobClient(
        host="https://clob.polymarket.com",
        key=PRIVATE_KEY,
        chain_id=CHAIN_ID,
        signature_type=SIGNATURE_TYPE,
        funder=FUNDER_ADDRESS,
        creds=creds
    )

    try:
        bal = client.get_balance_allowance(BalanceAllowanceParams(asset_type=AssetType.COLLATERAL))
        usdc_balance = int(bal['balance']) / 1e6
        print(f"[?] Saldo USDC disponível no CLOB: {usdc_balance}")
    except Exception as e:
        print(f"[!] Não foi possível obter saldo/allowance via API: {e}")

    market_data = item.get("raw_data", {})
    clob_ids = json.loads(market_data.get('clobTokenIds') or "[]")
    outcomes = json.loads(market_data.get('outcomes') or "[]")

    try:
        idx_yes = next(i for i, nome in enumerate(outcomes) if nome.lower() == "yes")
    except StopIteration:
        idx_yes = 0

    if idx_yes >= len(clob_ids):
        print("[!] Não há token YES disponível no clobTokenIds")
        return

    token_yes = clob_ids[idx_yes]

    base_price = float(item.get('yes_price') or 0)
    try:
        book = client.get_order_book(token_yes)
    except Exception as e:
        print(f"Aviso: não foi possível ler livro de ordens: {e}")

    if base_price <= 0:
        print("Preço inválido, abortando aposta.")
        return

    limit_margin = float(item.get('limit_margin', 0.0))
    limit_price = base_price + limit_margin
    limit_price = min(limit_price, 0.99)
    limit_price = round(limit_price, 4)

    size = math.floor((amount_usd / limit_price) * 10) / 10.0
    if size <= 0:
        msg_err = "Quantidade calculada zero, abortando."
        print(msg_err)
        enviar_mensagem_telegram(f"❌ {msg_err}")
        return

    msg_order = f"ordem {size} unidades @ {limit_price} (Base: {base_price} + Margem: {limit_margin}) => total ~${size * limit_price:.2f}"
    print(f"  {msg_order}")
    enviar_mensagem_telegram(f"⏳ Enviando...\n{msg_order}")

    try:
        if not DEBUG_MODE:
            resp = client.create_and_post_order(
                order_args=OrderArgs(
                    token_id=token_yes,
                    price=limit_price,
                    size=size,
                    side=Side.BUY
                ),
                options=PartialCreateOrderOptions(tick_size="0.01"),
                order_type=OrderType.GTC
            )
            status = resp.get('status', 'desconhecido')
            msg_success = f"🚀 Aposta real enviada com sucesso!\nStatus: <b>{status}</b>\nOrder ID: <code>{resp.get('orderID')}</code>"
            cleaned_success = msg_success.replace('<b>', '').replace('</b>', '').replace('<code>', '').replace('</code>', '')
            cleaned_success = re.sub(r'[^\x00-\x7F]+', '', cleaned_success)
            print(cleaned_success)
            enviar_mensagem_telegram(f"✅ {msg_success}")
            print("Resposta completa da ordem:", resp)
        else:
            print("DEBUG_MODE is True, skipping order placement.")
            enviar_mensagem_telegram(f"🔍 <b>DEBUG_MODE:</b> Ordem simulated com sucesso (YES).")
    except Exception as e:
        msg = str(e)
        if "not enough balance" in msg or "allowance" in msg:
            err_log = "Erro ao enviar ordem: parece faltar aprovação de USDC.\nVerifica saldo/allowance clob."
            print(err_log)
            enviar_mensagem_telegram(f"❌ {err_log}")
        else:
            print("Erro ao enviar ordem:", e)
            enviar_mensagem_telegram(f"❌ Erro ao enviar ordem:\n<code>{e}</code>")


if __name__ == "__main__":
    import sys
    target_location = sys.argv[1] if len(sys.argv) > 1 else None
    
    target_day_offset = None
    if len(sys.argv) > 2:
        try:
            target_day_offset = int(sys.argv[2])
        except ValueError:
            print(f"Aviso: day_offset '{sys.argv[2]}' inválido, será ignorado.")

    if len(sys.argv) > 3 and sys.argv[3].lower() == 'debug':
        DEBUG_MODE = True
        print("[DEBUG] Modo simulação ativado.")

    apostas, forecasts_info = processar_locais_e_obter_apostas(target_location, target_day_offset)
    msg_total = f"Total de {len(apostas)} apostas sugeridas encontradas."
    
    print(f"\n{msg_total}")
    enviar_mensagem_telegram(f"📊 <b>{msg_total}</b>\n{forecasts_info}")
    
    for aposta in apostas:
        apostar_no_mercado(aposta, amount_usd=aposta.get('suggested_bet', 2.0))

    enviar_mensagem_telegram("# ------------------------------ #")
