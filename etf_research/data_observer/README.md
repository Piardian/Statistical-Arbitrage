# Ücretsiz ETF veri gözlem modülü

Bu modül ücretsiz kamuya açık kaynakların gerçekten hangi alanları verdiğini yerelde kaydeder. Fiyat/ürün kimliği, olay zamanı ve eş zamanlı kotasyon olmadan veriyi stratejiye aktarmamak için ayrı bir veri kabul kontrolü içerir. Emir, hesap bağlantısı veya PnL üretmez. Mevcut kripto sistemi ve eski ETF sonuçları değiştirilmez.

## Ne kaydedilir?

Her isteğin başlangıç ve yanıt alınma zamanı, URL, HTTP durumu, ham yanıtı ve SHA-256 özeti; kaynağın kendi bildirdiği piyasa zamanı ve ürün adı ayrıca tutulur. Böylece "bilgisayara şimdi geldi" ile "fiyat şimdi oluştu" karıştırılmaz. Ham dosyalar kişisel yerel araştırma içindir; üçüncü kişilere yayımlanmaz.

`policy.json` iki bacak için zaman damgalı alış/satış ve miktar, doğrulanmış birimler, doğru ürün, gerçek zamanlı yayın, NBBO veya erişimi doğrulanmış belirli işlem yeri, en çok 2 saniyelik fiyat yaşı, en çok 1 saniyelik bacak saat farkı ve en çok 20 saniyelik doğrulanmış gün içi gösterge değerini arar. Bu eşikler işlem edge'i değildir; veri kabul koşullarıdır. Veri kabul edilse bile emirler ve kâr hesabı kapalı kalır.

Yahoo chart son işlem fiyatı verir; bu modül onu alış/satış kotasyonu yapmaz. IIV adaylarının sembolleri tek başına kimlik kanıtı sayılmaz. Normalleştirmede kimlik ve saat semantiği doğrulanmamış IIV adayları açıkça reddedilir. 401/403 cevabı tekrar denenmez; kimlik doğrulama engeli aşılmaya çalışılmaz. Ücretli plana veya başka servise otomatik geçiş yoktur.

## Çalıştırma

Workspace kökünden bir defalık gözlem:

```powershell
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\data_observer\observe.py
```

Bir dakikalık arayla iki kayıt alıp kendiliğinden durdurmak:

```powershell
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\data_observer\observe.py --count 2 --interval-seconds 60
```

Varsayılan bir gözlemdir. Arka plan servisi, Windows görevi veya sürekli izleme kurulmuş değildir. `--count` en fazla 20, aralık en az 30 saniyedir. Bilgisayar kapalıyken çalışmaz. HTTP istekleri tek sefer ve sınırlı bekleme süresiyle yapılır.

Test:

```powershell
.\work\.venv\Scripts\python.exe -B -m pytest .\outputs\etf_research\data_observer\test_observer.py -q -p no:cacheprovider
```

`RAPOR.html` son gözlemin raporu; `runs/` ham kanıt ve donmuş kod/politika kopyaları; `observation_log.jsonl` biriken gözlem günlüğü. Bunlar paper işlem günlüğü değildir.

## Diğer ücretsiz yolun sınırı

[Alpaca resmî veri kapsamı](https://docs.alpaca.markets/us/docs/about-market-data-api) ve [veri SSS](https://docs.alpaca.markets/us/docs/market-data-faq): Basic ücretsiz, canlı hisse verisi IEX ile sınırlı ve veri API anahtarları gerekiyor. IEX bütün ABD piyasasının NBBO'su değildir. Bu modülde Alpaca bağlantısı yapılandırılmış değildir; kullanıcı adına hesap açılmadı ve anahtar istenmedi. Hesap erişimi olsa bile ayrıca doğrulanmış aynı zamana ait gösterge değer kaynağı gerekecektir. Ücretsiz hesap tek başına bütün veri açığını kapatıyor diye sunulmaz.

Gösterge sembol adlandırmasının veri sağlayıcısına göre değiştiğini anlatan birincil kaynak: [Cboe LiveVol veri SSS](https://datashop.cboe.com/faqs). Bir sağlayıcıda kullanılan sembolün başka sağlayıcıya aynı ürünle taşındığı varsayılmaz.

Hafta sonu yapılan gözlemde fiyatların eski olması normaldir. Bu durum tek başına hafta içi akışın gecikmesini ölçmez. Alan ve ürün kimliği eksikleri ise ayrı bulgulardır; hafta içi çalıştırma otomatik olarak bu eksikleri gidermez.
