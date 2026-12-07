
import streamlit as st
import requests
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

st.set_page_config(page_title="اسکنر آربیتراژ مثلثی", layout="wide")
st.title("اسکنر آربیتراژ مثلثی")
st.caption("بررسی خودکار مسیرهای مثلثی با تومان و تتر، فقط درون هر صرافی.")

TIMEOUT = 15
HEADERS = {"User-Agent": "Mozilla/5.0"}
MAX_BOOKS = 60

QUOTES = [
    "USDT", "USDC", "IRT", "IRR", "TMN", "BTC",
    "ETH", "TRX", "DOGE", "XRP", "LTC", "BCH",
    "BNB", "TON", "ADA", "SOL", "DAI"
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
                price = item.get(
                    "price",
                    item.get("rate", item.get("p"))
                )
                qty = item.get(
                    "quantity",
                    item.get(
                        "amount",
                        item.get("volume", item.get("size", item.get("q")))
                    )
                )
            else:
                price, qty = item[0], item[1]

            price = number(price)
            qty = number(qty)

            if price > 0 and qty > 0:
                result.append((price, qty))

        except (TypeError, ValueError, IndexError, KeyError):
            continue

    return result


def split_pair(symbol, base=None, quote=None):
    if base and quote:
        return str(base).upper(), str(quote).upper()

    symbol = str(symbol).upper()
    symbol = (
        symbol.replace("/", "")
        .replace("-", "")
        .replace("_", "")
    )

    for q in sorted(QUOTES, key=len, reverse=True):
        if symbol.endswith(q) and len(symbol) > len(q):
            return symbol[:-len(q)], q

    return None, None


def unwrap_book(data):
    if not isinstance(data, dict):
        return {}

    current = data

    for _ in range(4):
        if any(
            key in current
            for key in ("bids", "asks", "bid", "ask", "buy", "sell")
        ):
            return current

        found = False

        for key in ("data", "result", "tick", "book", "orderbook"):
            value = current.get(key)

            if isinstance(value, dict):
                current = value
                found = True
                break

        if not found:
            break

    return current


def parse_book(data):
    data = unwrap_book(data)

    if not isinstance(data, dict):
        return [], []

    bids = data.get(
        "bids",
        data.get(
            "bid",
            data.get("buy", data.get("buy_orders", []))
        )
    )

    asks = data.get(
        "asks",
        data.get(
            "ask",
            data.get("sell", data.get("sell_orders", []))
        )
    )

    if isinstance(bids, dict):
        bids = bids.get("orders", bids.get("items", []))

    if isinstance(asks, dict):
        asks = asks.get("orders", asks.get("items", []))

    return normalize_levels(bids), normalize_levels(asks)


def add_book(storage, symbol, data, base=None, quote=None):
    base, quote = split_pair(symbol, base, quote)

    if not base or not quote or base == quote:
        return

    bids, asks = parse_book(data)

    if not bids or not asks:
        return

    storage[(base, quote)] = {
        "pair": (base, quote),
        "bids": sorted(bids, key=lambda x: x[0], reverse=True),
        "asks": sorted(asks, key=lambda x: x[0]),
        "time": time.time()
    }


# ---------------- NOBITEX ----------------

def fetch_nobitex():
    data = get_json(
        "https://apiv2.nobitex.ir/v3/orderbook/all"
    )

    books = {}

    if isinstance(data, dict):
        root = data.get("data", data)

        if isinstance(root, dict):
            for symbol, orderbook in root.items():
                if isinstance(orderbook, dict):
                    add_book(books, symbol, orderbook)

    return books


# ---------------- WALLEX ----------------

def fetch_wallex():
    data = get_json(
        "https://api.wallex.ir/v2/depth/all"
    )

    books = {}
    root = data

    if isinstance(data, dict):
        root = data.get("result", data)

    if isinstance(root, dict):
        for symbol, orderbook in root.items():
            if isinstance(orderbook, dict):
                add_book(books, symbol, orderbook)

    return books


# ---------------- BITPIN ----------------

def fetch_bitpin():
    data = get_json(
        "https://api.bitpin.org/api/v1/mkt/markets/"
    )

    rows = data.get("results", data) if isinstance(data, dict) else data

    if not isinstance(rows, list):
        return {}

    markets = []

    for row in rows:
        if not isinstance(row, dict):
            continue

        symbol = row.get("symbol", row.get("code", ""))

        base = row.get(
            "currency1",
            row.get("base_currency", row.get("baseAsset"))
        )

        quote = row.get(
            "currency2",
            row.get("quote_currency", row.get("quoteAsset"))
        )

        if not symbol:
            continue

        if not base or not quote:
            base, quote = split_pair(symbol)

        if base and quote:
            markets.append((symbol, base, quote))

    books = {}

    def fetch_one(item):
        symbol, base, quote = item

        url = (
            "https://api.bitpin.org/api/v1/mth/orderbook/"
            + str(symbol) + "/"
        )

        return symbol, base, quote, get_json(url)

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(fetch_one, item)
            for item in markets[:MAX_BOOKS]
        ]

        for future in as_completed(futures):
            try:
                symbol, base, quote, orderbook = future.result()
                add_book(books, symbol, orderbook, base, quote)
            except Exception:
                continue

    return books


# ---------------- TABDEAL ----------------

def fetch_tabdeal():
    # مسیر خواندنی رسمی اطلاعات بازار
    info = get_json(
        "https://api1.tabdeal.org/r/api/v1/exchangeInfo"
    )

    if isinstance(info, dict):
        info = info.get("data", info)

    symbols = info.get("symbols", []) if isinstance(info, dict) else []

    if not isinstance(symbols, list):
        return {}

    markets = []

    for item in symbols:
        if not isinstance(item, dict):
            continue

        symbol = item.get("symbol")
        base = item.get("baseAsset")
        quote = item.get("quoteAsset")

        if not symbol:
            continue

        if not base or not quote:
            base, quote = split_pair(symbol)

        if base and quote:
            markets.append((symbol, base, quote))

        if len(markets) >= MAX_BOOKS:
            break

    books = {}

    def fetch_one(item):
        symbol, base, quote = item

        # مسیر خواندنی دفتر سفارش تبدیل
        orderbook = get_json(
            "https://api1.tabdeal.org/r/api/v1/depth",
            params={
                "symbol": symbol,
                "limit": 100
            }
        )

        return symbol, base, quote, orderbook

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(fetch_one, item)
            for item in markets
        ]

        for future in as_completed(futures):
            try:
                symbol, base, quote, orderbook = future.result()
                add_book(books, symbol, orderbook, base, quote)
            except Exception:
                continue

    return books


# ---------------- EXIR ----------------

def fetch_exir():
    data = get_json(
        "https://api.exir.io/v2/orderbooks"
    )

    root = data.get("data", data) if isinstance(data, dict) else data
    books = {}

    if isinstance(root, dict):
        for symbol, orderbook in root.items():
            if isinstance(orderbook, dict):
                add_book(books, symbol, orderbook)

    elif isinstance(root, list):
        for orderbook in root:
            if not isinstance(orderbook, dict):
                continue

            symbol = orderbook.get(
                "symbol",
                orderbook.get("market", "")
            )

            if symbol:
                add_book(books, symbol, orderbook)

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

    if amount <= 0:
        return None

    # فروش دارایی پایه با سفارش‌های خرید
    if asset == base:
        remaining = amount
        received = 0.0

        for price, qty in book["bids"]:
            take = min(remaining, qty)
            received += take * price
            remaining -= take

            if remaining <= max(1e-12, amount * 1e-10):
                return received * (1 - fee)

        return None

    # خرید دارایی پایه با دارایی مظنه
    if asset == quote:
        remaining = amount
        received = 0.0

        for price, qty in book["asks"]:
            available_cost = price * qty
            spend = min(remaining, available_cost)

            received += spend / price
            remaining -= spend

            if remaining <= max(1e-8, amount * 1e-10):
                return received * (1 - fee)

        return None

    return None


# ---------------- TRIANGLE SCANNER ----------------

def scan_triangles(raw_books, start_asset, capital, fee):
    graph = {}

    for book in raw_books.values():
        base, quote = book["pair"]

        graph.setdefault(base, []).append((quote, book))
        graph.setdefault(quote, []).append((base, book))

    results = []
    seen = set()

    for asset_b, book1 in graph.get(start_asset, []):

        for asset_c, book2 in graph.get(asset_b, []):

            if asset_c in (start_asset, asset_b):
                continue

            for asset_back, book3 in graph.get(asset_c, []):

                if asset_back != start_asset:
                    continue

                # مسیر معکوس جداگانه بررسی می‌شود
                key = (asset_b, asset_c)

                if key in seen:
                    continue

                seen.add(key)

                amount_b = convert(
                    book1, start_asset, capital, fee
                )

                if amount_b is None or amount_b <= 0:
                    continue

                amount_c = convert(
                    book2, asset_b, amount_b, fee
                )

                if amount_c is None or amount_c <= 0:
                    continue

                final_amount = convert(
                    book3, asset_c, amount_c, fee
                )

                if final_amount is None:
                    continue

                profit = final_amount - capital

                results.append({
                    "دارایی شروع": start_asset,
                    "مسیر": (
                        f"{start_asset} → {asset_b} → "
                        f"{asset_c} → {start_asset}"
                    ),
                    "سرمایه اولیه": capital,
                    "مبلغ نهایی تخمینی": final_amount,
                    "سود خالص تخمینی": profit,
                    "درصد سود": profit / capital * 100
                })

    return sorted(
        results,
        key=lambda item: item["درصد سود"],
        reverse=True
    )


# ---------------- SETTINGS ----------------

st.sidebar.header("تنظیمات")

selected = st.sidebar.multiselect(
    "انتخاب صرافی‌ها",
    list(FETCHERS.keys()),
    default=list(FETCHERS.keys())
)

fee_percent = st.sidebar.number_input(
    "کارمزد هر معامله (درصد)",
    min_value=0.0,
    max_value=5.0,
    value=0.2,
    step=0.05
)

capital_irt = st.sidebar.number_input(
    "سرمایه اولیه به تومان (IRT)",
    min_value=1.0,
    value=10000000.0,
    step=1000000.0
)

capital_usdt = st.sidebar.number_input(
    "سرمایه اولیه به تتر (USDT)",
    min_value=0.01,
    value=100.0,
    step=10.0
)

minimum_profit = st.sidebar.number_input(
    "حداقل سود خالص (درصد)",
    min_value=0.0,
    max_value=100.0,
    value=0.0,
    step=0.05
)

st.warning(
    "این برنامه فقط فرصت احتمالی را نمایش می‌دهد. "
    "هیچ معامله یا انتقالی انجام نمی‌شود."
)

st.info(
    "محاسبات با قیمت‌های دفتر سفارش انجام می‌شوند؛ "
    "کارمزد واقعی، حداقل سفارش، دقت مقدار، لغزش و تأخیر داده "
    "ممکن است نتیجه واقعی را تغییر دهند."
)


# ---------------- RUN ----------------

if st.button("شروع اسکن", type="primary"):

    if not selected:
        st.warning("حداقل یک صرافی انتخاب کن.")

    else:
        all_results = []
        fee = fee_percent / 100

        start_options = [
            ("IRT", capital_irt),
            ("USDT", capital_usdt)
        ]

        for exchange in selected:

            st.write(f"در حال دریافت اطلاعات {exchange} ...")

            try:
                books = FETCHERS[exchange]()

                st.write(
                    f"{exchange}: تعداد {len(books)} بازار معتبر دریافت شد"
                )

                if not books:
                    st.warning(
                        f"{exchange}: دفتر سفارش قابل استفاده دریافت نشد."
                    )
                    continue

                for start_asset, capital in start_options:

                    results = scan_triangles(
                        books,
                        start_asset,
                        capital,
                        fee
                    )

                    for result in results:
                        result["صرافی"] = exchange
                        all_results.append(result)

            except requests.exceptions.Timeout:
                st.error(f"{exchange}: زمان پاسخ API تمام شد.")

            except requests.exceptions.RequestException as error:
                st.error(
                    f"{exchange}: خطای ارتباط با API: {error}"
                )

            except Exception as error:
                st.error(
                    f"{exchange}: خطای {type(error).__name__}: {error}"
                )

        filtered = [
            item for item in all_results
            if item["درصد سود"] >= minimum_profit
        ]

        filtered.sort(
            key=lambda item: item["درصد سود"],
            reverse=True
        )

        st.subheader("نتایج آربیتراژ مثلثی")

        irt_results = [
            item for item in filtered
            if item["دارایی شروع"] == "IRT"
        ]

        usdt_results = [
            item for item in filtered
            if item["دارایی شروع"] == "USDT"
        ]

        st.markdown("### فرصت‌های شروع با تومان")

        if irt_results:
            st.dataframe(
                irt_results,
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info(
                "در حال حاضر مسیر سودده با شروع تومان پیدا نشد."
            )

        st.markdown("### فرصت‌های شروع با تتر")

        if usdt_results:
            st.dataframe(
                usdt_results,
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info(
                "در حال حاضر مسیر سودده با شروع تتر پیدا نشد."
            )

        st.caption(
            "فقط مسیرهای داخل یک صرافی محاسبه شده‌اند؛ "
            "هیچ مسیر بین دو صرافی ساخته نمی‌شود."
        )

else:
    st.write(
        "صرافی‌ها و سرمایه را تنظیم کن و روی شروع اسکن بزن."
    )

st.caption(
    "نتایج تخمینی هستند و سود تضمین‌شده نیست. "
    "حداقل سفارش، دقت مقدار، کارمزد واقعی، لغزش قیمت و "
    "تأخیر دفتر سفارش باید پیش از هر تصمیم بررسی شوند."
)
