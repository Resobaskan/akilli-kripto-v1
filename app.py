import streamlit as st
import requests, pandas as pd, numpy as np, time
from concurrent.futures import ThreadPoolExecutor, as_completed

st.set_page_config(page_title='Akıllı Kripto V1', page_icon='₿', layout='wide')
BASES = ['https://data-api.binance.vision', 'https://api.binance.com', 'https://api1.binance.com', 'https://api2.binance.com']

st.markdown('''<style>
.stApp{background:#08111f;color:#e8eef8}.block-container{padding-top:1.3rem;max-width:1400px}
[data-testid="stMetric"]{background:#111f33;border:1px solid #233957;padding:14px;border-radius:12px}
div[data-testid="stDataFrame"]{border:1px solid #233957;border-radius:10px}
.stButton>button{background:#1d6eea;color:white;border:0;border-radius:9px;font-weight:600}
</style>''', unsafe_allow_html=True)

st.title('₿ Akıllı Kripto V1')
st.caption('Binance Spot USDT • Günlük yön → 4 saat teyit → 1 saat giriş • Demo işlem')

@st.cache_data(ttl=900, show_spinner=False)
def api_get(path, params=None):
    errors=[]
    for base in BASES:
        try:
            r=requests.get(base+path, params=params, timeout=12, headers={'User-Agent':'AkilliKriptoV1/1.0'})
            if r.status_code==451:
                errors.append(base+': 451 erişim engeli'); continue
            r.raise_for_status()
            return r.json(), base
        except Exception as e: errors.append(base+': '+str(e)[:120])
    raise RuntimeError('Binance veri kaynaklarına erişilemedi. '+' | '.join(errors))

def klines(symbol, interval, limit=230):
    data,_=api_get('/api/v3/klines', {'symbol':symbol,'interval':interval,'limit':limit})
    df=pd.DataFrame(data,columns=['t','o','h','l','c','v','ct','q','n','tb','tq','x'])
    for c in ['o','h','l','c','v']: df[c]=pd.to_numeric(df[c],errors='coerce')
    return df

def indicators(df):
    c=df.c; h=df.h; l=df.l
    for n in [20,50,200]: df[f'ema{n}']=c.ewm(span=n,adjust=False).mean()
    delta=c.diff(); gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rs=gain/loss.replace(0,np.nan); df['rsi']=100-(100/(1+rs))
    tr=pd.concat([h-l,(h-c.shift()).abs(),(l-c.shift()).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,adjust=False).mean(); up=h.diff(); down=-l.diff()
    plus=np.where((up>down)&(up>0),up,0); minus=np.where((down>up)&(down>0),down,0)
    pdi=100*pd.Series(plus,index=df.index).ewm(alpha=1/14,adjust=False).mean()/atr.replace(0,np.nan)
    mdi=100*pd.Series(minus,index=df.index).ewm(alpha=1/14,adjust=False).mean()/atr.replace(0,np.nan)
    dx=100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)
    df['adx']=dx.ewm(alpha=1/14,adjust=False).mean(); df['pdi']=pdi; df['mdi']=mdi; df['atr']=atr
    df['vol_ratio']=df.v/df.v.rolling(20).mean()
    return df

def analyze(symbol, heat_limit):
    d=indicators(klines(symbol,'1d')); h=indicators(klines(symbol,'4h')); e=indicators(klines(symbol,'1h'))
    a,b,c=d.iloc[-1],h.iloc[-1],e.iloc[-1]
    price=float(c.c); week_change=(float(d.c.iloc[-1])/float(d.c.iloc[-8])-1)*100 if len(d)>8 else 0
    daily_up=a.c>a.ema50 and a.ema50>a.ema200
    daily_down=a.c<a.ema50 and a.ema50<a.ema200
    h4_up=b.c>b.ema50 and b.pdi>b.mdi and b.adx>=18
    h1_entry=c.c>c.ema20 and c.ema20>c.ema50 and 40<=c.rsi<=70 and c.pdi>c.mdi
    if week_change>heat_limit: signal='AŞIRI YÜKSELMİŞ'
    elif daily_up and h4_up and h1_entry and c.vol_ratio>=0.8: signal='ALIM ADAYI'
    elif daily_down: signal='RİSKLİ / UZAK DUR'
    else: signal='BEKLE-TEYİT'
    return {'Coin':symbol.replace('USDT',''),'Fiyat (USDT)':price,'7G %':week_change,'Günlük':'YUKARI' if daily_up else ('AŞAĞI' if daily_down else 'KARARSIZ'),'4S':'OLUMLU' if h4_up else 'ZAYIF','1S RSI':float(c.rsi),'ADX':float(c.adx),'Hacim x':float(c.vol_ratio),'Sinyal':signal,'ATR':float(c.atr)}

if 'cash' not in st.session_state: st.session_state.cash=1000.0
if 'trades' not in st.session_state: st.session_state.trades=[]
if 'scan' not in st.session_state: st.session_state.scan=pd.DataFrame()

with st.sidebar:
    st.header('Tarama ayarları')
    max_coins=st.slider('Taranacak coin sayısı',20,150,60,10)
    heat_limit=st.slider('7 günlük aşırı yükseliş sınırı (%)',30,80,50,5)
    st.caption('Sinyal için 15 dakikalık grafik kullanılmaz. Veriler 15 dakika önbellekte tutulur.')
    if st.button('Önbelleği temizle / yenile',use_container_width=True):
        st.cache_data.clear(); st.rerun()

col1,col2,col3=st.columns(3)
col1.metric('Demo bakiye',f"{st.session_state.cash:,.2f} USDT")
col2.metric('Açık demo işlemi',sum(1 for x in st.session_state.trades if x['Durum']=='AÇIK'))
col3.metric('Kayıtlı işlem',len(st.session_state.trades))

if st.button('🚀 Kripto piyasasını tara',use_container_width=True):
    try:
        with st.spinner('Binance USDT pariteleri taranıyor...'):
            info,_=api_get('/api/v3/exchangeInfo')
            tickers,_=api_get('/api/v3/ticker/24hr')
            eligible={x['symbol'] for x in info['symbols'] if x.get('status')=='TRADING' and x.get('quoteAsset')=='USDT' and x.get('isSpotTradingAllowed',True)}
            t=[x for x in tickers if x['symbol'] in eligible and not any(k in x['symbol'] for k in ['UPUSDT','DOWNUSDT','BULLUSDT','BEARUSDT'])]
            t=sorted(t,key=lambda x:float(x.get('quoteVolume',0)),reverse=True)[:max_coins]
            rows=[]; errors=[]
            with ThreadPoolExecutor(max_workers=5) as pool:
                jobs={pool.submit(analyze,x['symbol'],heat_limit):x['symbol'] for x in t}
                for job in as_completed(jobs):
                    try: rows.append(job.result())
                    except Exception as ex: errors.append(jobs[job]+': '+str(ex)[:90])
            st.session_state.scan=pd.DataFrame(rows).sort_values(['Sinyal','7G %'],ascending=[True,False]) if rows else pd.DataFrame()
            st.success(f'{len(rows)} coin analiz edildi. Veri kaynağı: Binance Spot.')
            if errors: st.warning(f'{len(errors)} coin analiz edilemedi. İlk hata: {errors[0]}')
    except Exception as ex: st.error('Piyasa verisi alınamadı: '+str(ex))

st.subheader('Piyasa tarama sonuçları')
if not st.session_state.scan.empty:
    f=st.multiselect('Sinyal filtresi',sorted(st.session_state.scan['Sinyal'].unique()),default=sorted(st.session_state.scan['Sinyal'].unique()))
    view=st.session_state.scan[st.session_state.scan['Sinyal'].isin(f)].copy()
    st.dataframe(view.drop(columns=['ATR']),use_container_width=True,hide_index=True)
else: st.info('Henüz tarama yapılmadı. Soldaki ayarlarla coin sayısını seçip taramayı başlat.')

st.divider(); st.subheader('Sanal demo işlem aç')
if not st.session_state.scan.empty:
    symbols=st.session_state.scan['Coin'].tolist()
else: symbols=['BTC','ETH','XRP']
with st.form('open_trade'):
    x1,x2,x3,x4=st.columns(4)
    coin=x1.selectbox('Coin',symbols)
    default_price=float(st.session_state.scan.loc[st.session_state.scan.Coin==coin,'Fiyat (USDT)'].iloc[0]) if not st.session_state.scan.empty and coin in st.session_state.scan.Coin.values else 0.0
    entry=x2.number_input('Giriş fiyatı (USDT)',min_value=0.0,value=default_price,format='%.8f')
    amount=x3.number_input('Pozisyon tutarı (USDT)',min_value=5.0,max_value=float(max(5,st.session_state.cash)),value=float(min(50,st.session_state.cash)),step=5.0)
    stop_pct=x4.number_input('Stop (%)',min_value=0.5,max_value=30.0,value=3.0,step=0.5)
    submitted=st.form_submit_button('Sanal alım yap')
    if submitted:
        if entry<=0 or amount>st.session_state.cash: st.error('Fiyatı kontrol et veya demo bakiyeni aşma.')
        else:
            st.session_state.cash-=amount
            st.session_state.trades.append({'Coin':coin,'Giriş':entry,'Tutar':amount,'Miktar':amount/entry,'Stop':entry*(1-stop_pct/100),'Hedef 1':entry*(1+2*stop_pct/100),'Durum':'AÇIK','Çıkış':None,'K/Z':None})
            st.success('Sanal işlem açıldı. Gerçek emir gönderilmedi.'); st.rerun()

st.subheader('Demo portföyü')
if st.session_state.trades:
    for i,tr in enumerate(st.session_state.trades):
        if tr['Durum']=='AÇIK' and not st.session_state.scan.empty and tr['Coin'] in st.session_state.scan.Coin.values:
            current=float(st.session_state.scan.loc[st.session_state.scan.Coin==tr['Coin'],'Fiyat (USDT)'].iloc[0])
            tr['Anlık fiyat']=current; tr['Anlık K/Z']=(current-tr['Giriş'])*tr['Miktar']
    st.dataframe(pd.DataFrame(st.session_state.trades),use_container_width=True,hide_index=True)
    open_ids=[i for i,t in enumerate(st.session_state.trades) if t['Durum']=='AÇIK']
    if open_ids:
        with st.form('close_trade'):
            idx=st.selectbox('Kapatılacak açık işlem',open_ids,format_func=lambda i:f"{st.session_state.trades[i]['Coin']} • giriş {st.session_state.trades[i]['Giriş']}")
            manual=st.number_input('Çıkış fiyatı (USDT)',min_value=0.0,value=0.0,format='%.8f')
            close=st.form_submit_button('Sanal satışı kaydet')
            if close:
                tr=st.session_state.trades[idx]
                price=manual
                if price<=0 and not st.session_state.scan.empty and tr['Coin'] in st.session_state.scan.Coin.values: price=float(st.session_state.scan.loc[st.session_state.scan.Coin==tr['Coin'],'Fiyat (USDT)'].iloc[0])
                if price<=0: st.error('Çıkış fiyatı gir veya önce piyasayı tara.')
                else:
                    pnl=(price-tr['Giriş'])*tr['Miktar']; st.session_state.cash+=tr['Tutar']+pnl
                    tr.update({'Durum':'KAPALI','Çıkış':price,'K/Z':pnl}); st.success(f'Sanal satış kaydedildi. K/Z: {pnl:.2f} USDT'); st.rerun()
else: st.info('Henüz demo işlemi yok.')

st.caption('Uyarı: Bu uygulama eğitim ve sanal deneme içindir. Sinyaller teknik gösterge kurallarıyla üretilen yaklaşık filtrelerdir, yatırım tavsiyesi değildir. Emir göndermez ve API anahtarı istemez. Demo kayıtları uygulama oturumu sıfırlanınca silinebilir.')
