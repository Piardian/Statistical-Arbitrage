# Alpaca Paper hesabıyla ücretsiz IEX veri bağlantısı

Yerel ekran: **http://127.0.0.1:8767/**

Bu bağlantı SPY, IVV, VOO, QQQ ve QQQM'nin IEX alış/satış verisini alır. Hesap bakiyesi, pozisyonlar ve emir API'leri kullanılmaz. Ücretli SIP isteği veya otomatik ücretli plana geçiş yoktur. Mevcut kripto terminali ve tarihsel araştırmalar değiştirilmez. IIV/NAV ve işlem uygulanabilirliği hâlâ ayrıca doğrulanmalıdır. Yerel gölge deneyinin kuralları ve sınırları [SHADOW.md](SHADOW.md) içinde; bu deney NAV doğrulamasının yerine geçmez.

## Kurulum

1. Yerel ekrana git. Kapalıysa `BASLAT.cmd` çalıştır.
2. Kendi Alpaca **Paper** panelindeki API Key ID ve Secret Key değerlerini yerel forma gir.
3. **Kaydet ve veriyi dene** düğmesine bas. Sonuç ve varsa hata ekranda görünür.

Anahtarları sohbete yazmak gerekmez. Bu uygulama onları yalnız Windows Kimlik Bilgisi Yöneticisi'nde, `Codex.StatArb.AlpacaPaperData` hizmeti altında tutar. Desteklenmeyen bir kimlik deposunda düz dosya yedeğine geçmez. Sayfa alanları kayıttan sonra temizlenir. Anahtarlar durum API'sine, raporlara, loglara veya komut satırına yazılmaz. Kimlik deposunun varlığı ve uygulamanın güvenli davranışı test edildi; gerçek kullanıcının API erişimi ancak kendi anahtarlarıyla denendiğinde doğrulanır.

Anahtarın gerçekten Paper hesaba ait olduğu bu kod tarafından hesap sorgusuyla doğrulanmaz. Kullanıcı Paper anahtarını seçer; yazılım anahtar türünden bağımsız olarak yalnız sabit veri URL'sine GET gönderir. API sırrı HTTPS istek başlığında Alpaca'ya gönderilir. HTTP yönlendirmeleri izlenmez. Yerel kayıtlar yalnız izinli piyasa alanlarını ve zamanları içerir.

## Kayıt ve sınırlar

- **Bir ölçüm al**: bir veri isteği.
- **30 dakika veri kaydet**: 5 saniyelik beklemelerle sınırlı kayıt; süre ve 360 istek sınırı vardır. Başlatma/durdurma kullanıcı düğmesiyle yapılır. Hatalı kimlik, yetki veya oran sınırında otomatik yeniden deneme yapılmaz.
- **Kaydı durdur**: yeni istekleri durdurur. Devam eden veri isteği kısa süre sonra bitebilir.
- Günlük JSONL kayıtları `records/` altında. Bunlar işlem veya kazanç kayıtları değildir.

İstekler yalnız `https://data.alpaca.markets/v2/stocks/quotes/latest`, `symbols=SPY,IVV,VOO,QQQ,QQQM`, `feed=iex` şeklindedir. **8 Kasım 2026 düzeltmesi:** 3 Kasım 2025 ve sonraki kotasyon miktarları sağlayıcının güncel şemasına göre hisse adedidir; 100 ile çarpılmaz. Daha eski lot miktarları otomatik çevrilmez. Önceki kayıt dosyaları değiştirilmez; yeni yanıtlarda `size_units`, `bid_size_shares`, `ask_size_shares` ve `size_units_verified` alanları vardır. [Alpaca şema değişikliği](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change). Fiyatın kaynak zamanı ve bilgisayarın alma zamanı ayrı kaydedilir. Son ölçümden sonra fiyatın yaşı durum ekranında yeniden hesaplanır; ekran yenilendi diye fiyat güncel sayılmaz. Bacaklar arası saat farkı da izlenir.

Pazar/hafta sonu veya kapalı seansta eski zamanlı kotasyon gelmesi, erişimin başarısız olduğu anlamına gelmez. `CONNECTED_IEX` erişim/şema durumudur; gerçek zamanlılığın seans içinde ölçülmesi, iki ürünün senkron olması veya bütün strateji verisinin hazır olması anlamına gelmez. IEX bütün ABD NBBO'su değildir ve IEX'e emir yönlendirme erişimimiz bu modülle doğrulanmaz.

Yerel sunucu yalnız `127.0.0.1` üzerinde çalışır. Windows açılış görevi kurulmaz; uygulama çalışırken sayfa kapalı olsa da kullanıcı başlatmışsa sınırlı kayıt sürebilir. Anahtar girilmeden veri isteği yapılmaz. Veri kaydı ile gölge motoru ayrı düğmelerdir. Gölge motoru açıkken normal ABD seansında veri almayı sürdürür ve koşul oluşursa yalnız yerel varsayımsal dolum/PnL üretir. Harici broker emri göndermez. Kaynak akışının durması ve veri kayıt düğmesinin kapatılması gölge motorunu durdurmakla aynı şey değildir; gölge deneyi kendi durdurma düğmesinden kapatılır.

## Doğrulama

Workspace kökünden test (her çalıştırmada yeni bir `work/pytest-alpaca-*` geçici klasörü seç):

```powershell
.\work\.venv\Scripts\python.exe -B -m pytest .\outputs\etf_research\alpaca_bridge\test_bridge.py -q -p no:cacheprovider --basetemp .\work\pytest-alpaca-yeni
```

Kaynaklar: [Alpaca latest quotes uç noktası ve feed seçenekleri](https://docs.alpaca.markets/us/reference/stocklatestquotes-1), [quote alanları, zaman ve miktar birimleri](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data), [Paper Only hesabı ve IEX kapsamı](https://docs.alpaca.markets/us/docs/paper-trading).

Hesapsız alternatif de araştırıldı: Cboe resmî Book Viewer kendi borsalarının gerçek zamanlı defterini gösterdiğini açıklıyor. Sayfasındaki açık veri yolu bu ortamda 403 döndürdüğünden bağlanmadı; erişim engeli aşılmadı. [Cboe açıklaması](https://www.cboe.com/markets/us/equities/market-statistics/book-viewer).
