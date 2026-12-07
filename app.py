
import streamlit as st
import requests
import itertools
import time

st.set_page_config(page_title="اسکنر آربیتراژ مثلثی", layout="wide")
st.title("اسکنر آربیتراژ مثلثی")
st.caption("فقط پایش بازار عمومی؛ هیچ معامله یا انتقالی انجام نمی‌شود.")

TIMEOUT = 12
HEADERS = {"User-Agent": "Mozilla/5.0"}

QUOTES = [
    "USDT", "IRT", "IRR", "TMN", "BTC",
    "ETH", "USDC", "TRX", "DOGE", "XRP",
    "LTC", "BCH"
]

def get_json(url, params=None):
    response = requests.get(
        url,
        params=params,
        headers=HEADERS,
        timeout=TIMEOUT
    )
    response.raise_for_status()
    return response.json()

def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def normalize_levels(items):
    result = []

    if not isinstance(items, (list, tuple)):
        return result

    for item in items:
        try:
            if isinstance(item, dict):
                price = item.get("price", item.get("rate"))
                amount = item.get(
                    "quantity",
                    item.get("amount", item.get("volume"))
                )
            else:
                price, amount = item[0], item[1]

            price = number(price)
            amount = number(amount)

            if price > 0 and amount > 0:
                result.append((price, amount))

        except (TypeError, ValueError, IndexError):
            continue

    return result

def split_pair(symbol):
    symbol = str(symbol).upper()
    symbol = symbol.replace("/", "").replace("-", "").replace("_", "")

    for quote in sorted(QUOTES, key=len, reverse=True):
        if symbol.endswith(quote) and len(symbol) > len(quote):
            return symbol[:-len(quote)], quote

    return None, None

def parse_orderbook(data):
    if not isinstance(data, dict):
        return [], []

    if "data" in data and isinstance(data["data"], dict):
        data = data["data"]

    bids = data.get(
        "bids",
        data.get("buy", data.get("buy_orders", []))
    )

    asks = data.get(
        "asks",
        data.get("sell", data.get("sell_orders", []))
    )

    if isinstance(bids, dict):
        bids = bids.get("orders", [])

    if isinstance(asks, dict):
        asks = asks.get("orders", [])

    return normalize_levels(bids), normalize_levels(asks)

def save_book(storage, symbol, data):
    base, quote = split_pair(symbol)

    if not base or not quote:
        return

    bids, asks = parse_orderbook(data)

    if not bids or not asks:
        return

    storage[(base, quote)] = {
        "bids": sorted(bids, reverse=True),
        "asks": sorted(asks)
    }

# ---------------- NOBITEX ----------------

def fetch_nobitex():
    data = get_json(
        "https://apiv2.nobitex.ir/v3/orderbook/all"
    )

    books = {}

    if isinstance(data, dict):
        for symbol, orderbook in data.items():
            if isinstance(orderbook, dict):
                save_book(books, symbol, orderbook)

    return books

# ---------------- WALLEX ----------------

def fetch_wallex():
    data = get_json(
        "https://api.wallex.ir/v2/depth/all"
    )

    root = data.get("result", data) if isinstance(data, dict) else {}
    books = {}

    if isinstance(root, dict):
        for symbol, orderbook in root.items():
            if isinstance(orderbook, dict):
                save_book(books, symbol, orderbook)

    return books

# ---------------- BITPIN ----------------

def fetch_bitpin():
    markets = get_json(
        "https://api.bitpin.org/api/v1/mkt/markets/"
    )

    rows = markets.get("results", markets) if isinstance(markets, dict) else markets

    books = {}

    if not isinstance(rows, list):
        return books

    for row in rows[:80]:
        if not isinstance(row, dict):
            continue

        symbol = str(row.get("symbol", row.get("code", "")))

        if not symbol:
            continue

        try:
            data = get_json(
                f"https://api.bitpin.org/api/v1/mth/orderbook/{symbol}/"
            )

            save_book(books, symbol, data)
            time.sleep(0.08)

        except Exception:
            continue

    return books

# ---------------- TABDEAL ----------------

def fetch_tabdeal():
    info = get_json(
        "https://api1.tabdeal.org/api/v1/exchangeInfo"
    )

    symbols = info.get("symbols", []) if isinstance(info, dict) else []

    books = {}

    for item in symbols[:80]:
        if not isinstance(item, dict):
            continue

        symbol = str(item.get("symbol", ""))

        if not symbol:
            continue

        try:
            data = get_json(
                "https://api1.tabdeal.org/r/api/v1/depth",
                params={"symbol": symbol, "limit": 100}
            )

            save_book(books, symbol, data)
            time.sleep(0.08)

        except Exception:
            continue

    return books

# ---------------- EXIR ----------------

def fetch_exir():
    data = get_json(
        "https://api.exir.io/v2/orderbooks"
    )

    root = data.get("data", data) if isinstance(data, dict) else {}
    books = {}

    if isinstance(root, dict):
        for symbol, orderbook in root.items():
            if isinstance(orderbook, dict):
                save_book(books, symbol, orderbook)

    elif isinstance(root, list):
        for orderbook in root:
            if isinstance(orderbook, dict):
                symbol = orderbook.get(
                    "symbol",
                    orderbook.get("market", "")
                )

                save_book(books, symbol, orderbook)

    return books

FETCHERS = {
    "نوبیتکس": fetch_nobitex,
    "والکس": fetch_wallex,
    "بیت‌پین": fetch_bitpin,
    "تبدیل": fetch_tabdeal,
    "اکسیر": fetch_exir
}

# ---------------- CONVERSION ----------------

def convert(book, asset, amount, fee):
    base, quote = book["pair"]

    if asset == base:
        remaining = amount
        received = 0.0

        for price, quantity in book["bids"]:
            take = min(remaining, quantity)
            received += take * price
            remaining -= take

            if remaining <= 1e-12:
                return received * (1 - fee)

        return None

    if asset == quote:
        remaining = amount
        received = 0.0

        for price, quantity in book["asks"]:
            cost = price * quantity
            spend = min(remaining, cost)
            received += spend / price
            remaining -= spend

            if remaining <= 1e-8:
                return received * (1 - fee)

        return None

    return None

def scan_triangles(raw_books, start_asset, capital, fee):
    graph = {}

    for (base, quote), orderbook in raw_books.items():
        orderbook["pair"] = (base, quote)

        graph.setdefault(base, []).append((quote, orderbook))
        graph.setdefault(quote, []).append((base, orderbook))

    results = []
    seen = set()

    for asset_a in graph:
        for asset_b, book1 in graph[asset_a]:

            if asset_b == asset_a:
                continue

            for asset_c, book2 in graph.get(asset_b, []):

                if asset_c in (asset_a, asset_b):
                    continue

                for asset_back, book3 in graph.get(asset_c, []):

                    if asset_back != asset_a:
                        continue

                    cycle = (asset_a, asset_b, asset_c)

                    if cycle in seen:
                        continue

                    seen.add(cycle)

                    amount2 = convert(
                        book1, asset_a, capital, fee
                    )

                    if amount2 is None:
                        continue

                    amount3 = convert(
                        book2, asset_b, amount2, fee
                    )

                    if amount3 is None:
                        continue

                    final_amount = convert(
                        book3, asset_c, amount3, fee
                    )

                    if final_amount is None:
                        continue

                    profit = final_amount - capital

                    results.append({
                        "مسیر": f"{asset_a} → {asset_b} → {asset_c} → {asset_a}",
                        "سرمایه اولیه": capital,
                        "مبلغ نهایی": final_amount,
                        "سود خالص": profit,
                        "درصد سود": profit / capital * 100
                    })

    return sorted(
        results,
        key=lambda x: x["درصد سود"],
        reverse=True
    )

# ---------------- USER SETTINGS ----------------

st.sidebar.header("تنظیمات")

selected = st.sidebar.multiselect(
    "انتخاب صرافی‌ها",
    list(FETCHERS.keys()),
    default=["نوبیتکس"]
)

fee_percent = st.sidebar.number_input(
    "کارمزد هر معامله (درصد)",
    min_value=0.0,
    max_value=5.0,
    value=0.2,
    step=0.05
)

start_asset = st.sidebar.text_input(
    "دارایی شروع",
    value="IRT"
).strip().upper()

capital = st.sidebar.number_input(
    "سرمایه اولیه",
    min_value=0.000001,
    value=10000000.0,
    step=100000.0
)

minimum_profit = st.sidebar.number_input(
    "حداقل سود خالص (درصد)",
    min_value=0.0,
    max_value=100.0,
    value=0.0,
    step=0.05
)

st.warning(
    "این اسکنر فقط فرصت احتمالی را نمایش می‌دهد. "
    "سود تضمین‌شده نیست و هیچ معامله‌ای انجام نمی‌شود."
)

st.info(
    "کارمزد واقعی، حداقل سفارش، دقت مقدار، "
    "لغزش قیمت و تأخیر داده ممکن است نتیجه را تغییر دهند."
)

if st.button("شروع اسکن", type="primary"):

    fee = fee_percent / 100
    all_results = []

    for exchange in selected:

        st.write(f"در حال دریافت اطلاعات {exchange} ...")

        try:
            books = FETCHERS[exchange]()

            st.write(
                f"{exchange}: تعداد {len(books)} بازار دریافت شد"
            )

            if not books:
                continue

            results = scan_triangles(
                books,
                start_asset,
                capital,
                fee
            )

            for result in results:
                result["صرافی"] = exchange
                all_results.append(result)

        except Exception as error:
            st.error(
                f"خطا در {exchange}: {type(error).__name__}"
            )

    filtered = [
        item for item in all_results
        if item["درصد سود"] >= minimum_profit
    ]

    filtered.sort(
        key=lambda x: x["درصد سود"],
        reverse=True
    )

    st.subheader("نتایج")

    if filtered:
        st.dataframe(
            filtered,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.warning(
            "با تنظیمات فعلی فرصت سوددهی پیدا نشد "
            "یا اطلاعات بازار کافی دریافت نشد."
        )

else:
    st.write(
        "صرافی‌ها و تنظیمات را انتخاب کن و روی شروع اسکن بزن."
    )
