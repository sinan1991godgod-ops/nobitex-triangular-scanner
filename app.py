
import streamlit as st
import requests
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

st.set_page_config(page_title="اسکنر آربیتراژ مثلثی", layout="wide")
st.title("اسکنر آربیتراژ مثلثی")
st.caption("فقط آربیتراژ مثلثی درون هر صرافی؛ بدون معامله یا انتقال خودکار.")

TIMEOUT = 12
HEADERS = {"User-Agent": "Mozilla/5.0"}
MAX_BOOKS = 50

QUOTES = [
    "USDT", "USDC", "IRT", "IRR", "TMN", "BTC",
    "ETH", "TRX", "DOGE", "XRP", "LTC", "BCH",
    "BNB", "TON", "ADA", "SOL", "DAI"
]


def get_json(url, params=None):
    r = requests.get(
        url, params=params, headers=HEADERS, timeout=TIMEOUT
    )
    r.raise_for_status()
    return r.json()


def number(x):
    try:
        return float(x)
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
                qty = item.get(
                    "quantity",
                    item.get("amount", item.get("volume", item.get("size")))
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


def parse_book(data):
    if not isinstance(data, dict):
        return [], []

    if isinstance(data.get("data"), dict):
        data = data["data"]

    if isinstance(data.get("result"), dict):
        data = data["result"]

    # بعضی APIها دفتر سفارش را داخل یک کلید می‌گذارند
    if not any(k in data for k in (
        "bids", "asks", "bid", "ask", "buy", "sell"
    )):
        values = [v for v in data.values() if isinstance(v, dict)]
        if len(values) == 1:
            data = values[0]

    bids = data.get(
        "bids", data.get("bid", data.get("buy", data.get("buy_orders", [])))
    )
    asks = data.get(
        "asks", data.get("ask", data.get("sell", data.get("sell_orders", [])))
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
        "bids": sorted(bids, reverse=True),
        "asks": sorted(asks),
        "time": time.time()
    }


# ---------------- NOBITEX ----------------

def fetch_nobitex():
    data = get_json(
        "https://apiv2.nobitex.ir/v3/orderbook/all"
    )

    books = {}

    if isinstance(data, dict):
        for symbol, ob in data.items():
            if isinstance(ob, dict):
                add_book(books, symbol, ob)

    return books


# ---------------- WALLEX ----------------

def fetch_wallex():
    data = get_json(
        "https://api.wallex.ir/v2/depth/all"
    )

    root = data.get("result", data) if isinstance(data, dict) else {}
    books = {}

    if isinstance(root, dict):
        for symbol, ob in root.items():
            if isinstance(ob, dict):
                add_book(books, symbol, ob)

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
                symbol, base, quote, data = future.result()
                add_book(books, symbol, data, base, quote)
            except Exception:
                continue

    return books


# ---------------- TABDEAL ----------------

def fetch_tabdeal():
    info = get_json(
        "https://api1.tabdeal.org/api/v1/exchangeInfo"
    )

    symbols = info.get("symbols", []) if isinstance(info, dict) else []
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

        data = get_json(
            "https://api1.tabdeal.org/r/api/v1/depth",
            params={"symbol": symbol, "limit": 100}
        )

        return symbol, base, quote, data

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(fetch_one, item)
            for item in markets
        ]

        for future in as_completed(futures):
            try:
                symbol, base, quote, data = future.result()
                add_book(books, symbol, data, base, quote)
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
        for symbol, ob in root.items():
            if isinstance(ob, dict):
                add_book(books, symbol, ob)

    elif isinstance(root, list):
        for ob in root:
            if not isinstance(ob, dict):
                continue

            symbol = ob.get("symbol", ob.get("market", ""))

            if symbol:
                add_book(books, symbol, ob)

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
            cost = price * qty
            spend = min(remaining, cost)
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

                # هر ترتیب مسیر فقط یک بار محاسبه شود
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
        key=lambda x: x["درصد سود"],
        reverse=True
    )


# ---------------- SETTINGS ----------------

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
    "هیچ معامله یا انتقالی انجام نمی‌شود."
)

st.info(
    "کارمزد واقعی، حداقل سفارش، دقت مقدار، "
    "لغزش قیمت و تأخیر داده ممکن است نتیجه را تغییر دهند."
)


# ---------------- RUN ----------------

if st.button("شروع اسکن", type="primary"):

    if not selected:
        st.warning("حداقل یک صرافی انتخاب کن.")

    else:
        all_results = []
        fee = fee_percent / 100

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
            key=lambda x: x["درصد سود"],
            reverse=True
        )

        st.subheader("نتایج آربیتراژ مثلثی")

        if filtered:
            st.dataframe(
                filtered,
                use_container_width=True,
                hide_index=True
            )

        else:
            st.warning(
                "فرصت سوددهی با تنظیمات فعلی پیدا نشد "
                "یا عمق دفتر سفارش برای تکمیل مسیر کافی نبود."
            )

else:
    st.write(
        "صرافی‌ها و تنظیمات را انتخاب کن و روی شروع اسکن بزن."
    )

st.caption(
    "نتایج تخمینی هستند. وضعیت شبکه انتقال، حداقل سفارش، "
    "دقت مقدار و لغزش قیمت ممکن است در محاسبه کامل پوشش داده نشده باشند."
)
