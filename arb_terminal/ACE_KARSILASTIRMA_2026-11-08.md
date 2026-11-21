# Ace Trading karşılaştırma denetimi — 8 Kasım 2026

**Sonuç: Birebir Ace Trading sistemi kurulmuş değil. Kurulu ürün; kripto piyasasında canlı tarayıcı, DOM/tape, manuel emir arayüzü, basit çift ortalamaya dönüş PAPER otomasyonu ve kalıcı performans raporlamasıdır. Ace'in iç stratejisi, sinyal kuralları veya edge'i kopyalanmış/doğrulanmış değildir.**

Güncel gözlem: 08.11.2026 03:28:02 +03. Otomasyon PAPER modunda açık; iki veri bağlantısı da bağlı. Bu inceleme sırasında strateji kodu, parametreler ve çalışan süreç değiştirilmedi.

## Firma referansının kapsamı

Kullanıcının anlattığı ücretsiz kurum içi eğitim, mentorluk ve firma sermayesi modeli için Türkiye sitesi esas alındı. Türkiye [hakkımızda](https://acetrade.com.tr/tr/about-us-tr/) ve [program](https://acetrade.com.tr/tr/trading-program-tr/) sayfaları ABD borsalarındaki hisse, opsiyon ve ETF'leri anlatıyor. Bunlar tam bir strateji spesifikasyonu değil.

AceTrade'ın [kariyer sayfası](https://www.acetrade.com/career.html) Hammer Pro, tarayıcılar, Level 2 ve DMA'dan söz ediyor. Bu bilgi Türkiye masasının her ekran/konfigürasyonunu doğrulamaz. Önceki konuşmadaki Takion/Sterling iddiası bu kaynaklarla teyit edilmedi. Ücretli challenge/funded ürününün koşulları, kurum içi trader masasının koşullarıyla bir tutulmadı.

İncelenen resmi sayfalarda çift seçimi, ekonomik fiyatlama bağı, regresyon penceresi, giriş/çıkış eşikleri, order-flow filtresi ve emir yönlendirme algoritması açıklanmıyor. Bu yüzden 'onlar da ±2 Z / 240 dakika / iki maker bacak kullanıyor' denemez. Firmanın 'kanıtlanmış strateji' pazarlaması bağımsız performans doğrulaması yerine geçmez.

## Çalışan sistemde doğrulananlar

| Konu | Gerçek uygulama | Ace ile eşleşme hükmü |
|---|---|---|
| Evren | Binance USDⓈ-M, 20 kripto perpetual, 11 önceden seçilmiş çift | Türkiye programının açıklanan ABD menkul kıymet odağıyla eşleşmiyor |
| Fiyat modeli | Son 240 kapanmış 1 dakikalık log fiyat üzerinde OLS; her kapanışta yenileniyor | Ace'in modeli açıklanmadığından eşleşme doğrulanamaz |
| Giriş | 2 ≤ mutlak Z < 4; pozitif β 0,1–5, güncel veri, minimum miktar ve funding kapıları | Bu değerler bizim başlangıç varsayımlarımız |
| İlişki seçimi | Statik çift listesi; çalışan motorda eşbütünleşme / kalıcılık testi yok | 'Ekonomik bağ / mean reversion gösterildi' sonucu yok |
| DOM ve tape | Gerçek kamuya açık BBO, top-20 defter ve aggTrade akışı; ekran ve paper dolum girdisi | Otomatik sinyal filtresi olarak kullanılmıyor |
| RVOL | Sesli/görsel alarm | Otomatik yön/giriş koşulu değil |
| İki bacak | β oranına göre USD dağıtımı; iki bacak da pasif GTX simülasyonu | Ace'in yürütme politikası bilinmiyor |
| Kısmi hedge | 2 saniye ayrışma tetikleyicisi; toplam giriş en fazla 10 saniye | Ace kaynaklı değerler değil |
| Çıkış | 0,5 Z / sıfır geçişi; 4 Z stop; 3 USD zarar; 30 dakika; veri/funding kapıları | Ace kaynaklı değerler değil |
| Hesaplama | Giriş modeli ve miktarlar açık işlem boyunca sabit | Uygulanmış mühendislik tercihi; eşleşme kanıtı değil |
| Gerçek icra | Otomatik motor yalnız PAPER; görünür kuyruk varsayımı, 150ms gecikme | Gerçek broker kuyruğu, DMA, locate, marj ve exchange fill doğrulaması değil |
| Maliyet | Maker 2bp / taker 5bp model varsayımı; funding mümkünse gerçekleşmiş oranla uzlaştırılıyor | Ace/broker ücretleriyle eşleştirilmedi |
| Performans | Kalıcı çift/dolum defteri, günlük yedek, aylık rapor/CSV | Operasyonel raporlama; strateji edge'inin kanıtı değil |

Önemli teknik ayrım: Defter/tape verisi paper dolum hesabına giriyor; ancak piyasa alış-satış baskısı, emir akışı veya hacim filtresi otomatik giriş kararına katılmıyor. Ekranda profesyonel araçların bulunması aynı stratejinin çalıştığını göstermez.

## Mevcut forward PAPER kaydı — tüm geçmiş

- Giriş denemesi: **70**.
- Hiç dolum oluşmayan deneme: **58**.
- Dolumlu kapanış: **12**; tam iki bacağı dolmuş çift: **0**; kısmi giriş kapanışı: **12**.
- Kazanan/kaybeden: **0 / 12**.
- Hedef/stop kapanışı: **0 / 0**.
- Brüt model PnL: **-0.003625 USD**; modellenmiş ücret **0.664558 USD**; net **-0.668183 USD**.
- Hesabı eksik kayıt: **0**; muhasebe tutarsızlığı sayacı: **0**.

Bunlar gerçek hesap sonuçları değildir. Bu kesitte tam kurulmuş bir çiftin ortalamaya dönüş performansını henüz gözlemlemedik. Dolumlu kayıtlar kısmi bacakların kapatılmasından geliyor. Bu, hem iki bacaklı giriş tasarımını hem muhafazakâr paper dolum modelini araştırmayı gerektirir; bütün StatArb ailesinin veya Ace'in performansını ölçmez.

## Hedefi tamamlamak için eksik olanlar

1. Ace'in referans stratejisini somutlaştırmak: eğitim notu, resmi örnek, video veya tanımlanmış giriş/çıkış akışı. Bunlar olmadan birebir kopya iddiası kurulamaz.
2. Aynı ürün ve veri modelini belirlemek: hisse-hisse, hisse-ETF, ETF-bileşen veya başka hangi fiyatlama ilişkisi? Kamuya açık ürün kapsamı, seçilmiş kripto çiftleriyle aynı sayılmaz.
3. Sinyal kararında gerçekten kullanılacak mikro yapı koşullarını tanımlamak; sadece DOM/tape göstermek yeterli değildir.
4. İki bacağın dolum politikasını maliyetleriyle ayrı ölçmek. Örneğin ilk bacak maker / dolan kısım kadar agresif hedge, bir araştırma karşılaştırması olabilir; bu Ace'in yöntemi olarak sunulamaz ve geçmiş sonucu düzeltmek için sessizce uygulanamaz.
5. Uygun veri, gerçekçi icra ve maliyetler altında sabit kurallarla bağımsız forward kanıtı toplamak. Mevcut örneklem edge veya canlı geçiş dayanağı değildir.

Mevcut yazılım kullanılabilir bir başlangıç altyapısıdır. Kullanıcının 'Ace'in kullandığıyla aynı sistemi inşa etme' hedefi bu haliyle tamamlanmış sayılmamalıdır.

## Yerel kanıt dosyaları

- `ace_comparison_snapshot_2026-11-08.json`: anlık metrikler, kurallar ve kaynak özetleri.
- `config.json`: ürün evreni, 240 dakikalık model ve maliyet varsayımları.
- `engine.py`: OLS ve canlı veri/tarayıcı akışı.
- `auto_trader.py`: aday seçimi, iki pasif bacak, çıkış politikası.
- `broker.py`: paper kuyruk/dolum varsayımları.
- `performance.py`: kalıcı kapanışların rapor hesabı.
