import streamlit as st
import pandas as pd
import numpy as np
import requests
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor, as_completed

st.set_page_config(page_title='Akıllı Kripto', page_icon='₿', layout='wide')
st.markdown('''<style>
.stApp{background:#0b1220;color:#e8eef7}.block-container{padding-top:1.4rem;max-width:1450px}
[data-testid="stSidebar"]{background:#111d30} h1,h2,h3{color:#f4f7fb}
div[data-testid="stMetric"]{background:#172840;border:1px solid #2a405d;padding:12px;border-radius:13px}
.stButton>button{background:#16866f;color:white;border:0;border-radius:9px;font-weight:700;min-height:42px}
.stButton>button:hover{background:#20a487;color:white}
</style>''', unsafe_allow_html=True)

API='https://api.binance.com'
TZ=ZoneInfo('Europe/Istanbul')

def get_json(path, params=None):
    r=requests.get(API+path,params=params,timeout=15,headers={'User-Agent':'AkilliKripto/1.0'})
    r.raise_for_status(); return r.json()

@st.cache_data(ttl=900,show_spinner=False)
def universe():
    info=get_json('/api/v3/exchangeInfo'); ticks=get_json('/api/v3/ticker/24hr')
    allowed={x['symbol'] for x in info['symbols'] if x.get('status')=='TRADING' and x.get('isSpotTradingAllowed') and x.get('quoteAsset')=='USDT' and x.get('baseAsset') not in {'USDT','USDC','FDUSD','TUSD','BUSD','DAI'}}
    rows=[]
    for t in ticks:
        if t['symbol'] in allowed:
            rows.append({'Coin':t['symbol'],'24s %':float(t['priceChangePercent']),'Hacim USDT':float(t['quoteVolume']),'Fiyat':float(t['lastPrice'])})
    return pd.DataFrame(rows).sort_values('Hacim USDT',ascending=False).reset_index(drop=True)

@st.cache_data(ttl=300,show_spinner=False)
def candles(symbol,interval,limit=230):
    raw=get_json('/api/v3/klines',{'symbol':symbol,'interval':interval,'limit':limit})
    d=pd.DataFrame(raw,columns=['open_time','open','high','low','close','volume','close_time','qv','trades','tb','tq','ignore'])
    for c in ['open','high','low','close','volume']: d[c]=pd.to_numeric(d[c],errors='coerce')
    d['time']=pd.to_datetime(d.open_time,unit='ms',utc=True).dt.tz_convert(TZ)
    return d

def indicators(d):
    d=d.copy(); c=d.close
    for n in [20,50,200]: d[f'ema{n}']=c.ewm(span=n,adjust=False).mean()
    delta=c.diff(); gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rs=gain/loss.replace(0,np.nan); d['rsi']=100-100/(1+rs)
    tr=pd.concat([d.high-d.low,(d.high-c.shift()).abs(),(d.low-c.shift()).abs()],axis=1).max(axis=1)
    d['atr']=tr.ewm(alpha=1/14,adjust=False).mean()
    up=d.high.diff(); dn=-d.low.diff()
    pdm=pd.Series(np.where((up>dn)&(up>0),up,0),index=d.index); mdm=pd.Series(np.where((dn>up)&(dn>0),dn,0),index=d.index)
    pdi=100*pdm.ewm(alpha=1/14,adjust=False).mean()/d.atr.replace(0,np.nan); mdi=100*mdm.ewm(alpha=1/14,adjust=False).mean()/d.atr.replace(0,np.nan)
    dx=100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)
    d['pdi']=pdi; d['mdi']=mdi; d['adx']=dx.ewm(alpha=1/14,adjust=False).mean()
    d['vol_ratio']=d.volume/d.volume.rolling(20).mean().replace(0,np.nan)
    # UT Bot-style ATR trailing stop approximation (ATR multiplier 1); not TradingView's proprietary script.
    stop=np.full(len(d),np.nan)
    for i in range(1,len(d)):
        atr=d.atr.iloc[i]; prev=stop[i-1]
        if not np.isfinite(atr): continue
        if not np.isfinite(prev): prev=d.close.iloc[i-1]-atr
        if d.close.iloc[i]>prev and d.close.iloc[i-1]>prev: stop[i]=max(prev,d.close.iloc[i]-atr)
        elif d.close.iloc[i]<prev and d.close.iloc[i-1]<prev: stop[i]=min(prev,d.close.iloc[i]+atr)
        elif d.close.iloc[i]>prev: stop[i]=d.close.iloc[i]-atr
        else: stop[i]=d.close.iloc[i]+atr
    d['ut_stop']=stop
    d['ut_buy']=(d.close>d.ut_stop)&(d.close.shift()<=d.ut_stop.shift())
    d['ut_sell']=(d.close<d.ut_stop)&(d.close.shift()>=d.ut_stop.shift())
    return d

def structure(d):
    x=d.iloc[-2]; prior=d.iloc[-12:-2]
    hi=prior.high.max(); lo=prior.low.min()
    return ('Yukarı BOS' if x.close>hi else 'Aşağı BOS' if x.close<lo else 'Kırılım yok'), bool(x.close>hi), bool(x.close<lo)

def analyze(sym,heat_limit):
    try:
        day=indicators(candles(sym,'1d')); four=indicators(candles(sym,'4h')); hour=indicators(candles(sym,'1h'))
        D,F,H=day.iloc[-2],four.iloc[-2],hour.iloc[-2]
        up=D.close>D.ema200 and D.ema20>D.ema50; down=D.close<D.ema200 and D.ema20<D.ema50
        stc,bosup,bosdn=structure(four)
        weekly=(D.close/day.close.iloc[-9]-1)*100
        utbuy=bool(H.ut_buy); utsell=bool(H.ut_sell)
        confirm=F.close>F.ema20 and F.pdi>F.mdi
        momentum=48<=H.rsi<=72 and H.adx>=16 and H.pdi>H.mdi
        if weekly>=heat_limit: signal='AŞIRI YÜKSELMİŞ'; score=0
        elif up and confirm and momentum and utbuy: signal='ALIM ADAYI'; score=90+(5 if H.vol_ratio>=1 else 0)+(5 if bosup else 0)
        elif up and confirm and momentum: signal='BEKLE-TEYİT'; score=65
        elif down or utsell or bosdn: signal='RİSKLİ / UZAK DUR'; score=15
        else: signal='BEKLE'; score=40
        return {'Coin':sym,'Sinyal':signal,'Puan':min(score,100),'Günlük yön':'YUKARI' if up else 'AŞAĞI' if down else 'NÖTR','7 gün %':round(weekly,2),'Saatlik RSI':round(float(H.rsi),1),'ADX':round(float(H.adx),1),'Hacim x':round(float(H.vol_ratio),2) if pd.notna(H.vol_ratio) else np.nan,'UT Bot':'AL' if utbuy else 'SAT' if utsell else 'BEKLE','4s yapı':stc,'Fiyat':float(H.close),'ATR':float(H.atr),'Destek':float(four.low.iloc[-22:-2].min()),'Direnç':float(four.high.iloc[-22:-2].max())}
    except Exception as e: return {'Coin':sym,'Hata':str(e)[:140]}

if 'cash' not in st.session_state: st.session_state.cash=1000.0
if 'positions' not in st.session_state: st.session_state.positions=[]
if 'history' not in st.session_state: st.session_state.history=[]
if 'results' not in st.session_state: st.session_state.results=pd.DataFrame()

st.title('₿ AKILLI KRİPTO')
st.caption('Günlük yön  •  4 saatlik teyit  •  Saatlik giriş  •  Sanal işlem')
st.info('Yalnızca Binance Spot USDT piyasası. Gerçek emir gönderilmez ve API anahtarı gerekmez. Sinyaller garanti değildir.')
with st.sidebar:
    st.header('Tarama ayarları')
    count=st.select_slider('Taranacak coin sayısı',[20,30,50,75,100,150,200],value=30)
    minvol=st.number_input('Minimum 24 saatlik hacim (milyon USDT)',0.0,1000.0,2.0,1.0)
    heat=st.slider('7 günlük aşırı yükseliş sınırı (%)',20,100,50)
    st.divider(); st.subheader('Sanal portföy'); st.metric('Kullanılabilir bakiye',f"{st.session_state.cash:,.2f} USDT")
    st.caption('Başlangıç: 1.000 USDT. Kayıtlar oturum süresince tutulur.')

c1,c2,c3=st.columns(3)
with c1: scan=st.button('🔎 Şimdi tara',use_container_width=True)
with c2: st.metric('Veri yenileme önbelleği','5-15 dk')
with c3: st.metric('İşlem modu','DEMO')
if scan:
    try:
        with st.spinner('Binance verileri taranıyor...'):
            uni=universe(); uni=uni[uni['Hacim USDT']>=minvol*1_000_000].head(count)
            rows=[]
            prog=st.progress(0)
            with ThreadPoolExecutor(max_workers=4) as pool:
                fs=[pool.submit(analyze,s,heat) for s in uni.Coin.tolist()]
                for i,f in enumerate(as_completed(fs),1): rows.append(f.result()); prog.progress(i/len(fs))
            st.session_state.results=pd.DataFrame(rows)
            st.session_state.last=datetime.now(TZ).strftime('%d.%m.%Y %H:%M')
    except Exception as e: st.error(f'Piyasa verisi alınamadı: {e}')

if not st.session_state.results.empty:
    df=st.session_state.results.copy(); st.caption(f"Son tarama: {st.session_state.get('last','-')} • {len(df)} coin")
    if 'Sinyal' in df:
        a,b,c=st.columns(3); a.metric('Alım adayı',(df.Sinyal=='ALIM ADAYI').sum()); b.metric('Bekle',df.Sinyal.str.contains('BEKLE').sum()); c.metric('Riskli / aşırı',df.Sinyal.str.contains('RİSKLİ|AŞIRI',regex=True).sum())
        t1,t2,t3,t4=st.tabs(['⭐ Alım adayları','Tüm tarama','Aşırı yükselenler','Veri hataları'])
        with t1:
            buys=df[df.Sinyal=='ALIM ADAYI']; st.dataframe(buys,use_container_width=True,hide_index=True)
            if buys.empty: st.info('Filtreleri geçen alım adayı yok. İşlem yapmamak da bir karardır.')
        with t2: st.dataframe(df,use_container_width=True,hide_index=True)
        with t3: st.dataframe(df[df.get('7 gün %',pd.Series(dtype=float))>=heat],use_container_width=True,hide_index=True)
        with t4: st.dataframe(df[df.Hata.notna()] if 'Hata' in df else pd.DataFrame(),use_container_width=True,hide_index=True)

st.divider(); st.header('Sanal işlem defteri')
st.caption('Demo amaçlıdır. Pozisyonlar otomatik piyasa fiyatıyla güncellenmez; giriş ve çıkış fiyatlarını kendin girersin.')
left,right=st.columns(2)
with left:
    st.subheader('Sanal alım aç')
    choices=st.session_state.results.Coin.dropna().tolist() if not st.session_state.results.empty and 'Coin' in st.session_state.results else ['BTCUSDT','ETHUSDT','BNBUSDT','XRPUSDT']
    with st.form('buy'):
        coin=st.selectbox('Coin',choices); entry=st.number_input('Giriş fiyatı (USDT)',min_value=0.00000001,value=1.0,format='%.8f')
        amount=st.number_input('Pozisyon tutarı (USDT)',min_value=5.0,max_value=max(5.0,st.session_state.cash),value=min(50.0,max(5.0,st.session_state.cash)),step=5.0)
        stop=st.number_input('Zarar kes mesafesi (%)',0.5,20.0,3.0,0.5); submit=st.form_submit_button('Sanal alımı kaydet')
        if submit:
            if amount<=st.session_state.cash:
                st.session_state.cash-=amount; st.session_state.positions.append({'Coin':coin,'Giriş':entry,'Tutar':amount,'Miktar':amount/entry,'Stop':entry*(1-stop/100),'Açılış':datetime.now(TZ).strftime('%d.%m %H:%M')}); st.success('Sanal pozisyon kaydedildi.')
            else: st.error('Bakiye yetersiz.')
with right:
    st.subheader('Açık pozisyonlar')
    if st.session_state.positions:
        st.dataframe(pd.DataFrame(st.session_state.positions),use_container_width=True,hide_index=True)
        idx=st.selectbox('Kapatılacak pozisyon',range(len(st.session_state.positions)),format_func=lambda i:f"{i+1}. {st.session_state.positions[i]['Coin']}")
        exitp=st.number_input('Çıkış fiyatı (USDT)',min_value=0.00000001,value=1.0,format='%.8f',key='exitp')
        if st.button('Pozisyonu sanal kapat'):
            p=st.session_state.positions.pop(idx); proceeds=p['Miktar']*exitp; pnl=proceeds-p['Tutar']; st.session_state.cash+=proceeds
            st.session_state.history.append({**p,'Çıkış':exitp,'K/Z USDT':round(pnl,4),'K/Z %':round(pnl/p['Tutar']*100,2)}); st.success(f'Sanal işlem kapandı. K/Z: {pnl:+.4f} USDT')
    else: st.info('Henüz açık sanal pozisyon yok.')
if st.session_state.history: st.subheader('Kapanan işlemler'); st.dataframe(pd.DataFrame(st.session_state.history),use_container_width=True,hide_index=True)
st.caption('Not: UT Bot burada ATR tabanlı yaklaşık bir uygulamadır. Order Block/FVG ve mum formasyonları bu ilk sürümde henüz dahil değildir. Önce tarama ve demo altyapısını doğruluyoruz. Piyasa verisi geçici olarak kesilebilir.')
