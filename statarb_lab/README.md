# StatArb araştırma laboratuvarı

Bu paket **salt okunur araştırma** içindir. API anahtarı istemez; hesap veya emir uçlarına erişmez. Üretim botlarından bağımsızdır. Çalışan tarayıcı, kârlı strateji veya gerçek paper hesap dolumu anlamına gelmez.

## Dondurulmuş ilk deney

- Binance USDⓈ-M perpetual: ARB–OP, APT–SUI, ETH–SOL, BTC–ETH. Bunlar ekonomik ilişki hipotezleridir; denge bağı varsayılmaz.
- Her sembolde tam **10.080 kapanmış 1 dakikalık mum**, ortak saat ızgarası. Eksik/tekrarlı mum varsa durur; veri doldurulmaz.
- Log-fiyat OLS, sabit 10 gecikmeli Engle–Granger ve ADF. Dört çift üzerinde Holm aile düzeltmesi.
- Fiyat seviyelerinde birim kök reddedilmemesi, farklarda reddedilmesi yardımcı kapıdır; I(1) olduğunun ispatı değildir.
- β 0,1–5; tahmini AR(1) yarı ömür 2–1440 dakika. Önceden belirlenmiş araştırma eşikleridir; optimize edilmemiştir.
- Katsayılar, spread ortalaması ve standart sapması formasyon boyunca hesaplanır; takip eden oturumda sabit kalır. **24 saat sonra model sinyalleri kapanır.**
- Giriş: 2 ≤ |z| < 4. Çıkış: |z| ≤ 0,5 veya sıfır geçişi; stop: |z| ≥ 4; süre: 120 dakika. Veri/model kapısı kapanırsa yeni emir varsayılmaz, mevcut simüle risk ilk uygun kotasyonda kapatılmaya çalışılır.
- Akış koşulu: son 10 saniyedeki agresif alış/satış notional dengesinin hedge oranıyla birleştirilmiş, dönüş yönüne göre işaretlenmiş skoru ≥ 0,15. Yeterli akış ısınması yoksa koşul geçmez. Bu, tam Cont OFI değildir. İlk beş defter kademesinin dengesizliği ayrıca kaydedilir; işlem filtresi yapılmaz.

Formasyon ve model seçimi, bundan sonraki forward getirileri görülmeden dosyaya yazılır. Formasyon geçmişinden PnL üretilmez. Parametreler sonuçlara bakarak değiştirilirse yeni deney sayılır; önceki negatif sonuçlar saklanır.

## Kaydedilenler

İki ayrı WebSocket bağlantısı: `/public` üzerinden BBO ve 100ms depth; `/market` üzerinden aggTrade ve markPrice. REST snapshot sonrasında defter güncelleme zinciri denetlenir. Kopma, sıra boşluğu, eski kotasyon ve bağlantı hataları kayda girer. Kopan defter tekrar snapshot ile kurulmadan sinyal vermez.

Sıkıştırılmış `events.jsonl.gz`: ham mesajlar, yerel UTC/monotonik alınma zamanı, sıra numarası, snapshot, uygulanmış depth, normalleştirilmiş BBO, işlemler, mark, sinyal/engellenme nedenleri ve oturum sonu gerçekleşmiş funding geçmişi. Indicative funding oranı gerçekleşmiş ödeme sayılmaz. API anahtarı yoktur.

`status.json` her saniye yenilenir; `final_status.json` temiz kapanışı gösterir. Eksik kapanmış gzip için replay sonuç üretmez. Kaydı bitirmek için oturum klasörüne boş `STOP` dosyası koyulabilir; bu, funding sorguları ve dosya kapanışını bekler.

Kayıt en fazla 24 saat veya 512 MiB sıkıştırılmış dosya bütçesiyle sınırlıdır. Diskte 2 GiB altına düşerse temiz kapanır. Bu süreç Windows yeniden başladığında kendiliğinden başlamaz; görev zamanlayıcıya eklenmedi.

## Replay karşılaştırması

1. `spread_taker`: yalnız spread; iki bacak agresif giriş.
2. `flow_taker`: aynı spread kuralları + akış koşulu.
3. `spread_maker`: Y bacağı pasif, gerçekleşen her kısım için X bacağı gecikmeli agresif hedge.
4. `flow_maker`: aynı pasif uygulama + akış koşulu.

Her kol aynı kaydı bağımsız kullanır. Kol içinde ortak sembollerin görünür BBO likiditesi paylaşılır. İlk sermaye referansı 1.000 USD; çift başına sabit 200 USD brüt hedef. β log-fiyat modelinde parasal oran olarak kullanılır, X miktarı buna göre fiyatlarla çevrilir. Açık pozisyon miktarları işlem sırasında sabittir; beta yeniden hedge edilmez.

250ms emir gecikmesi; yalnız gecikmeden sonraki yeni ve geçerli kotasyonda agresif dolum. Görünür en iyi kademe miktarı yetmezse kısmi dolum; defterin daha derininden sınırsız işlem varsayılmaz. Giriş zaman aşımında bekleyen maker emirleri ve hedge emirleri iptal edilir; dolmuş tek bacak pozisyonu kapatılmaya çalışılır. Hedge tamamlanmadan pozisyon açık/başarılı çift işlem sayılmaz. Pasif emirde snapshot/BBO büyüklüğü önümüzdeki kuyruk sayılır; iptallerden kuyruk avantajı alınmaz. Fiyata dokunmak dolum değildir. Aynı fiyattaki doğru agresör işlemleri kuyruğu tüketir; RPI dışı `nq` varsa kullanılır. Emir etkinleşmesi çevresindeki belirsiz 100ms toplu işlemler doluma sayılmaz. Fiyatın içinden geçen işlemler dolum kredisi vermez; bu yaklaşım bazı gerçek dolumları kaçırabilir.

Baz varsayım: maker 2bp, taker 5bp, agresif doluma ek 1bp kayma. Gerçek kişisel ücret tarifesi değildir. Bid/ask zaten dolum fiyatındadır. 1,5x/2x stres, **aynı miktar ve dolumlarda** ücret ve ek kaymayı artırır; gerçekleşmiş funding gelirini veya gözlenen bid/ask farkını çarpmaz. Funding işareti, ilgili anda açık olan imzalı miktardan hesaplanır; ödeme markı eksikse PnL geçersiz olur.

Yalnız iki bacağı da girişte dolmuş, giriş hedge'i tamamlanmış ve iki bacağı da çıkışta kapanmış işlemler `closed_pair_trades` sayılır. Tek bacaklı giriş/çıkışlar `unpaired_unwinds` olarak ayrı raporlanır. Oturum sonunda açık pozisyonlar **kapanmış işlem sayılmaz**; MTM ayrıca raporlanır. Güncel değerleme yoksa net PnL `null` olur. Likidasyon, gerçek borsa marjı, piyasa etkisi, lot/kontrat yuvarlama ve gerçek kuyruk sırası henüz broker düzeyinde doğrulanmış değildir. Bu replay, araştırma dolum modelidir; gerçek işlem kaydı değildir. Önceki kısa örnekler artık dokunulmamış test sayılmaz.

## Çalıştırma

Bu workspace için araştırma Python ortamı `work/.venv` altında kuruldu. Başka bilgisayarda:

```powershell
python -m venv --system-site-packages work\.venv
& .\work\.venv\Scripts\python.exe -m pip install -r .\outputs\statarb_lab\requirements.txt
```

Workspace kökünden:

```powershell
& .\outputs\statarb_lab\run_research.ps1 -Action test
& .\outputs\statarb_lab\run_research.ps1 -Action prepare
& .\outputs\statarb_lab\run_research.ps1 -Action record -Seconds 600
& .\outputs\statarb_lab\run_research.ps1 -Action replay
```

`prepare` yeniden çalıştırmak, veri kesiti değiştiği için yeni formasyon sürümü yaratır; önceki dosyaları değiştirmez. `record`, son formasyonun config/kod özetlerini kontrol eder; değişiklik varsa durur. Tamamlanan belirli oturumu tekrar değerlendirmek için:

```powershell
& .\work\.venv\Scripts\python.exe -B .\outputs\statarb_lab\replay.py 'TAM_OTURUM_KLASORU'
```

## Edge kabulü

İlk aşama veri/bağlantı ve muhasebe doğrulamasıdır. Aday yoksa sinyal zorlanmaz. Minimum inceleme eşiği: en az 8 hafta, kol başına 100 kapanmış çift işlemi, maliyetlerin uzlaştırılması, 2x giderde pozitif sonuç, çoklu deneme dikkate alınmış blok güven aralığı ve akış ekinin aynı spread tabanına göre katkısı. Bunlar otomatik canlı onayı vermez. Bu sürüm kısa kayıttan güven aralığı veya edge hükmü üretmez; yeterli veri biriktiğinde ayrı doğrulama gerekir.

## Resmî kaynaklar

- [Binance WebSocket bağlantısı ve rota ayrımı](https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/websocket-market-streams/Connect)
- [Yerel emir defteri kurma ve sıra kontrolü](https://developers.binance.com/en/docs/products/derivatives-trading-usds-futures/websocket-market-streams/How-to-manage-a-local-order-book-correctly)
- [Public/BBO/depth şemaları](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/ws-streams/public)
- [İşlem/mark akışları](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/ws-streams/market)
- [Engle–Granger testi](https://www.statsmodels.org/stable/generated/statsmodels.tsa.stattools.coint.html)
