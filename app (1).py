import itertools
import requests
import streamlit as st

API_URL = "https://apiv2.nobitex.ir/v3/orderbook/all"
st.set_page_config(page_title="Nobitex Triangular Scanner", layout="wide")
st.title("اسکنر آربیتراژ مثلثی نوبیتکس")
st.warning("این ابزار فقط داده عمومی بازار را می‌خواند؛ هیچ سفارش یا انتقالی انجام نمی‌دهد. سودها تخمینی‌اند و تضمین‌شده نیستند.")

fee_pct = st.sidebar.number_input("کارمزد هر معامله (درصد)", min_value=0.0, max_value=5.0, value=0.2, step=0.05)
capital = st.sidebar.number_input("سرمایه شروع (تومان)", min_value=10000, value=10000000, step=100000)
refresh = st.sidebar.button("دریافت و بررسی دوباره")

@st.cache_data(ttl=8)
def fetch_books():
    r = requests.get(API_URL, timeout=20)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        books = data.get(" ಶ") if False else data
        if "status" in data and "orders" in data:
            return {}
        return books
    return {}

def normalize_books(raw):
    out = {}
    for symbol, book in raw.items():
        if not isinstance(book, dict):
            continue
        bids = book.get("bids") or []
        asks = book.get("asks") or []
        def levels(rows):
            result = []
            for row in rows:
                try:
                    if isinstance(row, dict):
                        p, q = float(row.get("price")), float(row.get("volume", row.get("amount")))
                    else:
                        p, q = float(row[0]), float(row[1])
                    if p > 0 and q > 0:
                        result.append((p, q))
                except (TypeError, ValueError, IndexError):
                    pass
            return result
        b, a = levels(bids), levels(asks)
        if b and a:
            out[str(symbol).lower()] = {"bids": sorted(b, reverse=True), "asks": sorted(a)}
    return out

def parse_symbol(symbol):
    # Nobitex market symbols are commonly BASEQUOTE, e.g. btcusdt or btcirt.
    quotes = ("usdt", "irt", "rls", "btc", "eth")
    s = symbol.lower().replace("-", "").replace("_", "")
    for q in quotes:
        if s.endswith(q) and len(s) > len(q):
            return s[:-len(q)], q
    return None

def sell_base(book, amount):
    remaining, received = amount, 0.0
    for price, qty in book["bids"]:
        take = min(remaining, qty)
        received += take * price
        remaining -= take
        if remaining <= 1e-12:
            return received
    return None

def buy_base(book, quote_amount):
    remaining, acquired = quote_amount, 0.0
    for price, qty in book["asks"]:
        cost = price * qty
        spend = min(remaining, cost)
        acquired += spend / price
        remaining -= spend
        if remaining <= 1e-8:
            return acquired
    return None

def convert(books, src, dst, amount):
    fee = fee_pct / 100
    # Sell src for dst when market is SRC/DST.
    direct = books.get(src + dst)
    if direct:
        value = sell_base(direct, amount)
        return value * (1-fee) if value is not None else None
    # Buy src using dst when market is SRC/DST, inverse direction.
    inverse = books.get(dst + src)
    if inverse:
        value = buy_base(inverse, amount)
        return value * (1-fee) if value is not None else None
    return None

try:
    raw = fetch_books()
    books = normalize_books(raw)
    parsed = {s: parse_symbol(s) for s in books}
    parsed = {s: pair for s, pair in parsed.items() if pair}
    currencies = sorted({c for pair in parsed.values() for c in pair})
    st.caption(f"بازارهای دفتر سفارش معتبر دریافت‌شده: {len(books)}")
    if not books:
        st.error("ساختار پاسخ API با نسخه فعلی برنامه سازگار نبود یا داده‌ای دریافت نشد.")
        st.info("این نسخه اولیه است و ممکن است به‌دلیل تغییر API نوبیتکس نیاز به اصلاح داشته باشد.")
    else:
        routes = []
        start = "irt"
        fee = fee_pct / 100
        for mid1, mid2 in itertools.permutations([c for c in currencies if c != start], 2):
            amount1 = convert(books, start, mid1, float(capital))
            if amount1 is None:
                continue
            amount2 = convert(books, mid1, mid2, amount1)
            if amount2 is None:
                continue
            amount3 = convert(books, mid2, start, amount2)
            if amount3 is None:
                continue
            profit = amount3 - capital
            routes.append((profit, mid1, mid2, amount3))
        routes.sort(reverse=True)
        if routes:
            st.subheader("بهترین مسیرهای پیدا‌شده")
            rows = []
            for profit, a, b, final_amount in routes[:20]:
                rows.append({"مسیر": f"IRT → {a.upper()} → {b.upper()} → IRT",
                             "مبلغ نهایی (تومان)": round(final_amount, 2),
                             "سود/زیان تخمینی (تومان)": round(profit, 2),
                             "درصد": round(profit / capital * 100, 4)})
            st.dataframe(rows, use_container_width=True)
        else:
            st.info("با داده‌های فعلی و سرمایه انتخاب‌شده، مسیر کامل قابل محاسبه پیدا نشد.")
    st.caption("محدودیت‌ها: کارمزد واقعی حساب، حداقل سفارش، دقت مقدار، لغزش قیمت، تأخیر و تغییر دفتر سفارش ممکن است نتیجه را عوض کند. قبل از هر تصمیم، قیمت‌ها را در خود صرافی بررسی کنید.")
except Exception as e:
    st.error(f"خطا در دریافت داده عمومی نوبیتکس: {e}")
    st.caption("هیچ دسترسی خصوصی یا کلید API استفاده نشده است.")
