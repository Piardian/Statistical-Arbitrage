# Ücretsiz ETF göreli değer araştırması — v1

8 Kasım 2026. Sonuçlar hesaplanmadan protokol yazılmıştır. Bu retrospektif araştırmadır; daha önce hiç görülmemiş ileri veri veya Ace'in kurum içi reçetesi değildir. Parametre taraması yapılmaz. Mevcut kripto terminali değiştirilmez. Hiçbir aracı hesaba veya emir API'sine bağlanılmaz.

## Ekonomik gerekçe ve kaynaklar

SPY, IVV ve VOO aynı S&P 500 endeksini izlemeyi hedefleyen farklı fonlardır. Bu ortak hedef karşılaştırma gerekçesidir; eşit ürün, risksiz arbitraj veya garanti yakınsama anlamına gelmez. Yapı, dağıtım zamanı, masraf ve izleme farkları kalıcı farklar yaratabilir.

- [SPY — fon sağlayıcısı](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy)
- [IVV — fon sağlayıcısı](https://www.ishares.com/us/products/239726/ishares-core-sp-500-etfUSdollars)
- [VOO — fon sağlayıcısı](https://investor.vanguard.com/investment-products/etfs/profile/voo)
- [Yahoo günlük fiyat ve düzeltilmiş fiyat tanımları](https://finance.yahoo.com/quote/SPY/history/)
- [Ücretsiz Alpaca canlı verisinin IEX kapsamı](https://docs.alpaca.markets/us/docs/about-market-data-api)

Bu pilot NAV arbitrajı değildir; aynı endeksi izleyen fonların gerçekleşmiş göreli toplam getirisini araştırır. NAV ve tüm piyasayı kapsayan anlık kotasyon geçmişi kullanılmaz.

## Önceden sabitlenen hesap

1. Her fonun günlük kapanışları ve ex-date nakit dağıtımları indirilir. İleriye dönük kümülatif endeks: I[t] = I[t-1] × (Close[t] + Dividend[t]) / Close[t-1]. Yahoo'nun sonradan geriye düzeltilmiş Adj Close sütunu sinyal veya işlem fiyatı olarak kullanılmaz. Sağlayıcının geçmiş revizyonları ayrıca giderilmiş değildir.
2. İki endeksin log oranı alınır. Bugünkü oran, yalnız önceki 60 ortak seansın ortalama ve örnek standart sapmasıyla karşılaştırılır. Her çiftte beta=1 ve başlangıçta eşit dolar bacakları kullanılır; istatistiksel beta optimizasyonu yapılmaz.
3. 2 ≤ |Z| < 4 olduğunda ucuz bacak alış, pahalı bacak satış sinyali üretilir. İşlem bir sonraki ortak seansın açılışında modellenir. Her çift bağımsızdır, aynı anda en fazla bir pozisyon taşır.
4. Çıkışlarda giriş sinyalindeki ortalama ve sapma dondurulur. |Z| ≤ 0.5 veya ortalama geçişi hedef; |Z| ≥ 4 stop; 10 seans zaman çıkışıdır. Sinyal kapanışta, çıkış ertesi açılışta gerçekleşir. Gün içi TP/SL iddiası yoktur. Açık işlemler dönem sonunda hayali fiyattan kapatılmaz; ayrı raporlanır.
5. İşlem başı brüt tutar 10.000 varsayımsal USD, her bacak 5.000 USD'dir. Kesirli miktar bir araştırma kolaylığıdır; gerçek açığa satış/kesirli işlem uygunluğu doğrulanmamıştır. Borç alınan miktar sürekli yeniden dengelenmez.
6. Her bacağın her giriş/çıkışında komisyon 0.5 baz puan, olumsuz kayma 1 baz puan; short ödünç yıllık %3 varsayılır. Short tarafın temettü yükümlülüğü düşülür, long tarafın temettüsü eklenir. Ex-date ekonomik alacak/borç kaydıdır; gerçek ödeme tarihi, vergi, faiz ve broker muhasebesi modellenmez. Maliyetlerin iki katı ayrıca raporlanır. Bunlar doğrulanmış broker ücretleri değildir.
7. Geliştirme 2020–2022, doğrulama 2023–2024, ayrılmış retrospektif test 2025–6 Kasım 2026. 2018–2019 yalnız ısınma/veri kontrolüdür. Dönemler bağımsız ve pozisyonsuz başlar. Sonuç görülünce eşik veya çift değiştirilmez. Üç çift aynı fonları paylaştığından bağımsız fırsatlar veya birleştirilmiş portföy getirisi sayılmaz.

## Veri ve sonuç sınırları

Ham yanıtlar, indirilen tarihler, URL'ler, SHA-256 özetleri ve protokol/kod kopyası saklanır. Tekrarlı, eksik, geleceğe ait, uyumsuz OHLC, sıfır hacimli veri veya split saptanırsa sonuç hesabı engellenir. Ortak veri aralığındaki eksik seanslar sessizce atılmaz. Harici borsa takvimi ve ikinci bağımsız fiyat kaynağı doğrulaması henüz yoktur; bütün fonlarda aynı anda eksik olan günler bu kontrolle bulunamaz.

Dağıtım kayıtları sağlayıcı verisidir; ihraççı kayıtlarıyla satır satır uzlaştırılmadan veri doğrulaması tamamlanmış sayılmaz. Ücretsiz fiyat erişimi, geçmiş bid/ask ve dolum kanıtı sağlamaz. Net pozitif sonuç çıksa bile gerçek işlem hazırlığı veya kanıtlanmış edge ilan edilmez. İlk teslimat veri fizibilitesi, tekrarlanabilir araştırma ve maliyet duyarlılığıdır.
