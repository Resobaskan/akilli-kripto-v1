import streamlit as st
import requests
import pandas as pd
import numpy as np
import sqlite3

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

st.set_page_config(
    page_title='Akıllı Kripto V1',
    page_icon='₿',
    layout='wide'
)

BASES = [
    'https://data-api.binance.vision',
    'https://api.binance.com',
    'https://api1.binance.com',
    'https://api2.binance.com'
]

DB_PATH = Path(__file__).with_name('demo_portfolio.db')


# -----------------------------
# VERİTABANI
# -----------------------------

def db_connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value REAL NOT NULL
            )
        ''')

        conn.execute('''
            CREATE TABLE IF NOT EXISTS portfolio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                coin TEXT NOT NULL,
                entry REAL NOT NULL,
                amount REAL NOT NULL,
                quantity REAL NOT NULL,
                stop REAL NOT NULL,
                target1 REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'AÇIK',
                exit_price REAL,
                pnl REAL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                closed_at TEXT
            )
        ''')

        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES('cash', 1000.0)"
        )


def load_demo_data():
    with db_connect() as conn:
        cash_row = conn.execute(
            "SELECT value FROM settings WHERE key='cash'"
        ).fetchone()

        rows = conn.execute(
            'SELECT * FROM portfolio ORDER BY id DESC'
        ).fetchall()

    cash = float(cash_row['value']) if cash_row else 1000.0

    trades = []

    for r in rows:
        trades.append({
            'ID': int(r['id']),
            'Coin': r['coin'],
            'Giriş': float(r['entry']),
            'Tutar': float(r['amount']),
            'Miktar': float(r['quantity']),
            'Stop': float(r['stop']),
            'Hedef 1': float(r['target1']),
            'Durum': r['status'],
            'Çıkış': r['exit_price'],
            'K/Z': r['pnl'],
            'Açılış zamanı': r['created_at'],
            'Kapanış zamanı': r['closed_at']
        })

    return cash, trades


def open_demo_trade(coin, entry, amount, stop_pct):

    if entry <= 0 or amount <= 0:
        raise ValueError('Fiyat ve işlem tutarı sıfırdan büyük olmalı.')

    with db_connect() as conn:
        conn.execute('BEGIN IMMEDIATE')

        cash_row = conn.execute(
            "SELECT value FROM settings WHERE key='cash'"
        ).fetchone()

        cash = float(cash_row['value']) if cash_row else 1000.0

        if amount > cash:
            raise ValueError('Demo bakiyen bu işlem için yetersiz.')

        quantity = amount / entry

        stop = entry * (1 - stop_pct / 100)
        target = entry * (1 + 2 * stop_pct / 100)

        conn.execute(
            "UPDATE settings SET value=? WHERE key='cash'",
            (cash - amount,)
        )

        conn.execute('''
            INSERT INTO portfolio
            (coin, entry, amount, quantity, stop, target1, status)
            VALUES (?, ?, ?, ?, ?, ?, 'AÇIK')
        ''', (
            coin,
            entry,
            amount,
            quantity,
            stop,
            target
        ))


def close_demo_trade(trade_id, exit_price):

    with db_connect() as conn:
        conn.execute('BEGIN IMMEDIATE')

        row = conn.execute(
            "SELECT * FROM portfolio WHERE id=?",
            (trade_id,)
        ).fetchone()

        if row is None:
            raise ValueError('İşlem kaydı bulunamadı.')

        if row['status'] != 'AÇIK':
            raise ValueError('Bu işlem zaten kapatılmış.')

        pnl = (
            (exit_price - float(row['entry']))
            * float(row['quantity'])
        )

        cash_row = conn.execute(
            "SELECT value FROM settings WHERE key='cash'"
        ).fetchone()

        cash = float(cash_row['value']) if cash_row else 1000.0

        conn.execute(
            "UPDATE settings SET value=? WHERE key='cash'",
            (cash + float(row['amount']) + pnl,)
        )

        conn.execute('''
            UPDATE portfolio
            SET status='KAPALI',
                exit_price=?,
                pnl=?,
                closed_at=CURRENT_TIMESTAMP
            WHERE id=?
        ''', (exit_price, pnl, trade_id))

    return pnl


init_db()


# -----------------------------
# TASARIM
# -----------------------------

st.markdown('''
<style>
.stApp {
    background: #08111f;
    color: #e8eef8;
}

.block-container {
    padding-top: 1.3rem;
    max-width: 1400px;
}

[data-testid="stMetric"] {
    background: #111f33;
    border: 1px solid #233957;
    padding: 14px;
    border-radius: 12px;
}

div[data-testid="stDataFrame"] {
    border: 1px solid #233957;
    border-radius: 10px;
}

.stButton>button {
    background: #1d6eea;
    color: white;
    border: 0;
    border-radius: 9px;
    font-weight: 600;
}
</style>
''', unsafe_allow_html=True)


st.title('₿ Akıllı Kripto V1')

st.caption(
    'Binance Spot USDT • Günlük yön → 4 saat teyit → 1 saat giriş • Demo işlem'
)


# -----------------------------
# BINANCE VERİLERİ
# -----------------------------

@st.cache_data(ttl=900, show_spinner=False)
def api_get(path, params=None):

    errors = []

    for base in BASES:
        try:
            r = requests.get(
                base + path,
                params=params,
                timeout=12,
                headers={'User-Agent': 'AkilliKriptoV1/1.0'}
            )

            if r.status_code == 451:
                errors.append(base + ': 451 erişim engeli')
                continue

            r.raise_for_status()

            return r.json(), base

        except Exception as e:
            errors.append(base + ': ' + str(e)[:120])

    raise RuntimeError(
        'Binance veri kaynaklarına erişilemedi. '
        + ' | '.join(errors)
    )


def klines(symbol, interval, limit=230):

    data, _ = api_get(
        '/api/v3/klines',
        {
            'symbol': symbol,
            'interval': interval,
            'limit': limit
        }
    )

    df = pd.DataFrame(
        data,
        columns=[
            't', 'o', 'h', 'l', 'c', 'v',
            'ct', 'q', 'n', 'tb', 'tq', 'x'
        ]
    )

    for col in ['o', 'h', 'l', 'c', 'v']:
        df[col] = pd.to_numeric(
            df[col],
            errors='coerce'
        )

    return df


# -----------------------------
# TEKNİK GÖSTERGELER
# -----------------------------

def indicators(df):

    c = df.c
    h = df.h
    l = df.l

    for n in [20, 50, 200]:
        df[f'ema{n}'] = c.ewm(
            span=n,
            adjust=False
        ).mean()

    delta = c.diff()

    gain = delta.clip(lower=0).ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    loss = (-delta.clip(upper=0)).ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    rs = gain / loss.replace(0, np.nan)

    df['rsi'] = 100 - (100 / (1 + rs))

    tr = pd.concat([
        h - l,
        (h - c.shift()).abs(),
        (l - c.shift()).abs()
    ], axis=1).max(axis=1)

    atr = tr.ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    up = h.diff()
    down = -l.diff()

    plus = np.where(
        (up > down) & (up > 0),
        up,
        0
    )

    minus = np.where(
        (down > up) & (down > 0),
        down,
        0
    )

    pdi = (
        100
        * pd.Series(plus, index=df.index).ewm(
            alpha=1/14,
            adjust=False
        ).mean()
        / atr.replace(0, np.nan)
    )

    mdi = (
        100
        * pd.Series(minus, index=df.index).ewm(
            alpha=1/14,
            adjust=False
        ).mean()
        / atr.replace(0, np.nan)
    )

    dx = (
        100
        * (pdi - mdi).abs()
        / (pdi + mdi).replace(0, np.nan)
    )

    df['adx'] = dx.ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    df['pdi'] = pdi
    df['mdi'] = mdi
    df['atr'] = atr

    df['vol_ratio'] = (
        df.v / df.v.rolling(20).mean()
    )

    return df


# -----------------------------
# COIN ANALİZİ
# -----------------------------

def analyze(symbol, heat_limit):

    d = indicators(klines(symbol, '1d'))
    h = indicators(klines(symbol, '4h'))
    e = indicators(klines(symbol, '1h'))

    a = d.iloc[-1]
    b = h.iloc[-1]
    c = e.iloc[-1]

    price = float(c.c)

    week_change = (
        (float(d.c.iloc[-1]) / float(d.c.iloc[-8]) - 1) * 100
        if len(d) > 8 else 0
    )

    daily_up = (
        a.c > a.ema50
        and a.ema50 > a.ema200
    )

    daily_down = (
        a.c < a.ema50
        and a.ema50 < a.ema200
    )

    h4_up = (
        b.c > b.ema50
        and b.pdi > b.mdi
        and b.adx >= 18
    )

    h1_entry = (
        c.c > c.ema20
        and c.ema20 > c.ema50
        and 40 <= c.rsi <= 70
        and c.pdi > c.mdi
    )

    if week_change > heat_limit:
        signal = 'AŞIRI YÜKSELMİŞ'

    elif daily_up and h4_up and h1_entry and c.vol_ratio >= 0.8:
        signal = 'ALIM ADAYI'

    elif daily_down:
        signal = 'RİSKLİ / UZAK DUR'

    else:
        signal = 'BEKLE-TEYİT'

    return {
        'Coin': symbol.replace('USDT', ''),
        'Fiyat (USDT)': price,
        '7G %': week_change,
        'Günlük': (
            'YUKARI' if daily_up
            else ('AŞAĞI' if daily_down else 'KARARSIZ')
        ),
        '4S': 'OLUMLU' if h4_up else 'ZAYIF',
        '1S RSI': float(c.rsi),
        'ADX': float(c.adx),
        'Hacim x': float(c.vol_ratio),
        'Sinyal': signal,
        'ATR': float(c.atr)
    }


# -----------------------------
# DEMO BAKİYESİ VE KAYITLAR
# -----------------------------

st.session_state.cash, st.session_state.trades = load_demo_data()

if 'scan' not in st.session_state:
    st.session_state.scan = pd.DataFrame()


# -----------------------------
# TARAMA AYARLARI
# -----------------------------

with st.sidebar:

    st.header('Tarama ayarları')

    max_coins = st.slider(
        'Taranacak coin sayısı',
        20, 150, 60, 10
    )

    heat_limit = st.slider(
        '7 günlük aşırı yükseliş sınırı (%)',
        30, 80, 50, 5
    )

    st.caption(
        'Sinyal için 15 dakikalık grafik kullanılmaz. '
        'Veriler 15 dakika önbellekte tutulur.'
    )

    if st.button(
        'Önbelleği temizle / yenile',
        use_container_width=True
    ):
        st.cache_data.clear()
        st.rerun()


# -----------------------------
# ÜST BİLGİLER
# -----------------------------

col1, col2, col3 = st.columns(3)

col1.metric(
    'Demo bakiye',
    f"{st.session_state.cash:,.2f} USDT"
)

col2.metric(
    'Açık demo işlemi',
    sum(
        1 for x in st.session_state.trades
        if x['Durum'] == 'AÇIK'
    )
)

col3.metric(
    'Kayıtlı işlem',
    len(st.session_state.trades)
)


# -----------------------------
# PİYASA TARAMASI
# -----------------------------

if st.button(
    '🚀 Kripto piyasasını tara',
    use_container_width=True
):

    try:

        with st.spinner(
            'Binance USDT pariteleri taranıyor...'
        ):

            info, _ = api_get('/api/v3/exchangeInfo')
            tickers, _ = api_get('/api/v3/ticker/24hr')

            eligible = {
                x['symbol']
                for x in info['symbols']
                if x.get('status') == 'TRADING'
                and x.get('quoteAsset') == 'USDT'
                and x.get('isSpotTradingAllowed', True)
            }

            t = [
                x for x in tickers
                if x['symbol'] in eligible
                and not any(
                    k in x['symbol']
                    for k in [
                        'UPUSDT',
                        'DOWNUSDT',
                        'BULLUSDT',
                        'BEARUSDT'
                    ]
                )
            ]

            t = sorted(
                t,
                key=lambda x: float(x.get('quoteVolume', 0)),
                reverse=True
            )[:max_coins]

            rows = []
            errors = []

            with ThreadPoolExecutor(max_workers=5) as pool:

                jobs = {
                    pool.submit(
                        analyze,
                        x['symbol'],
                        heat_limit
                    ): x['symbol']
                    for x in t
                }

                for job in as_completed(jobs):

                    try:
                        rows.append(job.result())

                    except Exception as ex:
                        errors.append(
                            jobs[job] + ': ' + str(ex)[:90]
                        )

            if rows:
                st.session_state.scan = (
                    pd.DataFrame(rows)
                    .sort_values(
                        ['Sinyal', '7G %'],
                        ascending=[True, False]
                    )
                )
            else:
                st.session_state.scan = pd.DataFrame()

            st.success(
                f'{len(rows)} coin analiz edildi. '
                'Veri kaynağı: Binance Spot.'
            )

            if errors:
                st.warning(
                    f'{len(errors)} coin analiz edilemedi. '
                    f'İlk hata: {errors[0]}'
                )

    except Exception as ex:

        st.error(
            'Piyasa verisi alınamadı: ' + str(ex)
        )


# -----------------------------
# TARAMA SONUÇLARI
# -----------------------------

st.subheader('Piyasa tarama sonuçları')

if not st.session_state.scan.empty:

    f = st.multiselect(
        'Sinyal filtresi',
        sorted(st.session_state.scan['Sinyal'].unique()),
        default=sorted(
            st.session_state.scan['Sinyal'].unique()
        )
    )

    view = st.session_state.scan[
        st.session_state.scan['Sinyal'].isin(f)
    ].copy()

    st.dataframe(
        view.drop(columns=['ATR']),
        use_container_width=True,
        hide_index=True
    )

else:

    st.info(
        'Henüz tarama yapılmadı. '
        'Soldaki ayarlarla coin sayısını seçip taramayı başlat.'
    )


# -----------------------------
# DEMO İŞLEM AÇMA
# -----------------------------

st.divider()
st.subheader('Sanal demo işlem aç')

if not st.session_state.scan.empty:
    symbols = st.session_state.scan['Coin'].tolist()
else:
    symbols = ['BTC', 'ETH', 'XRP', 'STRK']


with st.form('open_trade'):

    x1, x2, x3, x4 = st.columns(4)

    coin = x1.selectbox('Coin', symbols)

    if (
        not st.session_state.scan.empty
        and coin in st.session_state.scan.Coin.values
    ):

        default_price = float(
            st.session_state.scan.loc[
                st.session_state.scan.Coin == coin,
                'Fiyat (USDT)'
            ].iloc[0]
        )

    else:
        default_price = 0.0

    entry = x2.number_input(
        'Giriş fiyatı (USDT)',
        min_value=0.0,
        value=default_price,
        format='%.8f'
    )

    cash = max(
        0.0,
        float(st.session_state.cash)
    )

    if cash >= 5:

        amount = x3.number_input(
            'Pozisyon tutarı (USDT)',
            min_value=5.0,
            max_value=cash,
            value=min(50.0, cash),
            step=5.0
        )

    else:

        amount = x3.number_input(
            'Pozisyon tutarı (USDT)',
            min_value=0.0,
            max_value=cash,
            value=0.0,
            disabled=True
        )

    stop_pct = x4.number_input(
        'Stop (%)',
        min_value=0.5,
        max_value=30.0,
        value=3.0,
        step=0.5
    )

    submitted = st.form_submit_button(
        'Sanal alım yap'
    )

    if cash < 5:
        st.warning(
            'Demo bakiyesi yetersiz. '
            'Yeni işlem açmak için en az 5 USDT gerekli.'
        )

    if submitted:

        if cash < 5:
            st.error(
                'Demo bakiyesi yeni işlem için yetersiz.'
            )

        elif entry <= 0 or amount > cash:
            st.error(
                'Fiyatı kontrol et veya demo bakiyeni aşma.'
            )

        else:

            try:

                open_demo_trade(
                    coin,
                    float(entry),
                    float(amount),
                    float(stop_pct)
                )

                st.success(
                    'Sanal işlem kaydedildi. '
                    'Gerçek emir gönderilmedi.'
                )

                st.rerun()

            except Exception as ex:

                st.error(
                    'Demo işlem kaydedilemedi: ' + str(ex)
                )


# -----------------------------
# DEMO PORTFÖYÜ
# -----------------------------

st.subheader('Demo portföyü')

if st.session_state.trades:

    display_trades = []

    for tr in st.session_state.trades:

        row = dict(tr)

        if (
            tr['Durum'] == 'AÇIK'
            and not st.session_state.scan.empty
            and tr['Coin'] in st.session_state.scan.Coin.values
        ):

            current = float(
                st.session_state.scan.loc[
                    st.session_state.scan.Coin == tr['Coin'],
                    'Fiyat (USDT)'
                ].iloc[0]
            )

            row['Anlık fiyat'] = current

            row['Anlık K/Z'] = (
                (current - tr['Giriş']) * tr['Miktar']
            )

        display_trades.append(row)

    st.dataframe(
        pd.DataFrame(display_trades),
        use_container_width=True,
        hide_index=True
    )

    open_trades = [
        t for t in st.session_state.trades
        if t['Durum'] == 'AÇIK'
    ]

    if open_trades:

        with st.form('close_trade'):

            selected = st.selectbox(
                'Kapatılacak açık işlem',
                open_trades,
                format_func=lambda t: (
                    f"#{t['ID']} {t['Coin']} "
                    f"• giriş {t['Giriş']}"
                ),
                key='close_trade_id'
            )

            manual = st.number_input(
                'Çıkış fiyatı (USDT)',
                min_value=0.0,
                value=0.0,
                format='%.8f'
            )

            close = st.form_submit_button(
                'Sanal satışı kaydet'
            )

            if close:

                price = float(manual)

                if (
                    price <= 0
                    and not st.session_state.scan.empty
                    and selected['Coin'] in st.session_state.scan.Coin.values
                ):

                    price = float(
                        st.session_state.scan.loc[
                            st.session_state.scan.Coin == selected['Coin'],
                            'Fiyat (USDT)'
                        ].iloc[0]
                    )

                if price <= 0:

                    st.error(
                        'Çıkış fiyatı gir veya önce piyasayı tara.'
                    )

                else:

                    try:

                        pnl = close_demo_trade(
                            int(selected['ID']),
                            price
                        )

                        st.success(
                            f'Sanal satış kaydedildi. '
                            f'K/Z: {pnl:.2f} USDT'
                        )

                        st.rerun()

                    except Exception as ex:

                        st.error(
                            'Satış kaydedilemedi: ' + str(ex)
                        )

else:

    st.info('Henüz demo işlemi yok.')


# -----------------------------
# ALT BİLGİ
# -----------------------------

st.caption(
    'Uyarı: Bu uygulama eğitim ve sanal deneme içindir. '
    'Sinyaller teknik gösterge kurallarıyla üretilen yaklaşık filtrelerdir, '
    'yatırım tavsiyesi değildir. Emir göndermez ve API anahtarı istemez. '
    'Demo kayıtları SQLite veritabanında tutulur ve sayfa yenilendiğinde korunur. '
    'Streamlit Cloud ortamında yeniden dağıtım veya sunucu değişiminde '
    'yerel veritabanı kalıcılığı garanti değildir.'
)
