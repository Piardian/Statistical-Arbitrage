# Ücretsiz eş zamanlı veri erişimi: ilk gözlem

8 Kasım 2026. **Yerel kayıt ve veri kabul modülü kuruldu; denenmiş açık kaynaklar bu gözlemde işlem analizi için kabul koşullarını karşılamadı.** Bu, bütün ücretsiz kaynakların imkânsız olduğunun kanıtı değildir. Mevcut ücretsiz erişimde neyin eksik olduğunu kayda geçiren somut sonuçtur.

## Gerçekte gözlenen

| Kaynak | HTTP | Elde edilen | Neden yeterli değil? |
|---|---:|---|---|
| Yahoo SPY chart | 200 | Son işlem fiyatı ve bildirilen piyasa zamanı | Zaman damgalı alış/satış ve miktarlar yok |
| Yahoo IVV chart | 200 | Son işlem fiyatı ve bildirilen piyasa zamanı | Zaman damgalı alış/satış ve miktarlar yok |
| Yahoo `^SPY-IV` adayı | 200 | Sayısal değer, zaman ve ürün adı | Ad alanı `Northern Trust Quality Dividend`; SPY kimliğiyle çelişiyor, eşleme doğrulanmadı |
| Yahoo `^IVV-IV` adayı | 200 | Sayısal değer ve kısaltılmış isim | Resmî ihraççı eşlemesi, zaman semantiği ve gerçek zamanlılık doğrulanmadı |
| Yahoo quote erişim denemesi | 401 | Yetkisiz erişim cevabı | Alış/satış veri erişimi bu oturumsuz uç noktada yok; tekrar/bypass yapılmadı |

Başarılı kaydın zamanları, URL'leri, ham yanıtları ve hash'leri `latest.json` içindeki çalışmada. Her kaydın alındığı zaman ile kaynağın bildirdiği piyasa zamanı ayrıdır. Kaydedilen chart fiyat zamanları 6 Kasım 2026 kapanışıdır; gözlem hafta sonu yapılmıştır. Eski piyasa zamanı bu koşulda normaldir. Hafta içi gecikmesi test edilmiş sayılmaz; alış/satış alanlarının ve kimlik kanıtının eksikliği ise ayrı bir sorundur.

## Ne çalışıyor?

- Tek seferlik veya sayısı sınırlanmış yerel gözlem ve kalıcı JSONL günlüğü.
- Ham yanıt, olay/indirme zamanı ayrımı, kaynak kimliği ve hash arşivi.
- Doğru ürün, gerçek zamanlı yayın, senkron saat, alınabilir/satılabilir fiyat, miktar/birim ve piyasa kapsamı kontrolleri.
- Eski NAV'yi anlık gösterge değeri yerine kullanmayı ve grafik fiyatını alış/satış kotasyonu saymayı engelleyen kontroller.
- Veri tamamen kabul edilse bile emir ve PnL üretmeyen tasarım.

16 test geçti. Kontroller arasında gecikmiş veri, gelecek zamanlı fiyat, farklı saatli bacaklar, yanlış fon adı, sonsuz/bozuk fiyat, miktar eksikliği, mükerrer kotasyon ve günlük NAV'yi anlık değer sayma durumları var. İlk denemede boş zaman damgasında oluşan hata düzeltildi ve gerçek yanıtla ilgili regresyon kontrolü eklendi; ardından kaynak gözlemi başarıyla tamamlandı.

Bu sürekli arka plan servisi değildir. Windows görevi kurulmadı. Kullanıcı `KAYIT_AL.cmd` ile yeni bir gözlem alabilir veya README'deki sınırlı tekrar komutunu çalıştırabilir. Mevcut kripto otomasyonu ve önceki araştırma sonuçları değişmedi.

## Ücretsiz başka yol var mı?

Alpaca belgelerine göre e-posta ile açılabilen Paper Only hesap ücretsiz IEX verisine erişebilir. [Paper hesabı açıklaması](https://docs.alpaca.markets/us/docs/paper-trading). Ancak IEX tek işlem yeridir; tüm ABD piyasasının NBBO'su değildir. [Veri kapsamı](https://docs.alpaca.markets/us/docs/market-data-faq). Hesap veya API bağlantısı burada kurulmadı. Böyle bir bağlantı tek başına SPY/IVV için doğrulanmış eş zamanlı gösterge değerini de sağlamış sayılmaz.

Bu nedenle kullanıcıya hesap açtırmanın bütün eksikleri çözeceği söylenmiyor. Ücretsiz veriye ilişkin sonraki kabul şartı yine aynı: doğru ürünün aynı referans zamanındaki kotasyon ve değer bilgisi. Bu sağlanmadan ETF modelini emir botuna bağlamak veya kârlılık iddiası üretmek desteklenmiyor. Ücretli veri/abonelik alınmadı, ücretsiz şartı korunuyor.
