# İlk ücretsiz ETF araştırmasının sonucu

8 Kasım 2026. **Altyapı çalıştı; bu günlük işlem kuralı maliyet sonrası edge göstermedi.** Otomatik ETF emir sistemine veya gerçek paraya geçiş yapılmadı. Mevcut kripto terminalinin kodu ve ayarları değiştirilmedi.

## Veri fizibilitesi

Hesap veya ücretli abonelik gerektirmeyen Yahoo uç noktasından SPY, IVV ve VOO için fon başına 2.225 ortak günlük kayıt indirildi: 2 Ocak 2018–6 Kasım 2026. Eksik OHLCV, tarih uyuşmazlığı, tekrarlı tarih veya split görülmedi. Dağıtım kayıtlarına da erişildi. Ham yanıtlar, URL ve indirme zamanları hash ile arşivlendi. İnternetsiz tekrar aynı sonuçları üretmek üzere destekleniyor.

Bu, günlük araştırma için bir ilk veri kontrolüdür. İhraççı dağıtımlarıyla tam uzlaştırma, bağımsız fiyat kontrolü ve harici borsa takvimi doğrulaması tamamlanmadı. Bid/ask ve gerçek emir dolum geçmişi bulunmuyor. Sağlayıcı geçmiş kayıtlarını değiştirebilir; veriler zamanında bilinen girdilerin arşivi değildir. Ücretsiz arayüzün sürekli erişilebilirliği garanti değildir.

## Sabit kurallı ayrılmış retrospektif test

Dönem: 1 Ocak 2025–6 Kasım 2026. Her çift ayrı değerlendirilmiştir. İşlem başı brüt 10.000 USD varsayımsal büyüklük, eşit dolar long/short. Tabloda gerçekleşmiş kapanış sonucu vardır; hesap sermayesi getirisi değildir.

| Çift | Kapanan işlem | Kazanan / kaybeden | Hedef / stop / zaman | Maliyet sonrası net USD | Dönem sonunda açık |
|---|---:|---:|---:|---:|---:|
| SPY–IVV | 18 | 0 / 18 | 17 / 1 / 0 | −79,86 | 0 |
| SPY–VOO | 22 | 0 / 22 | 20 / 2 / 0 | −92,33 | 1 |
| IVV–VOO | 19 | 0 / 19 | 19 / 0 / 0 | −66,69 | 1 |

Açık işlemlerin son kapanıştan değerlenmiş, gerçekleşmemiş netleri sırasıyla 0,00; −2,37 ve −1,85 USD'dir; gelecekteki çıkış maliyeti dahil değildir. Satırlar birbirine eklenerek portföy performansı çıkarılamaz; ortak fonlar kullanırlar. İki kat maliyet senaryosunda gerçekleşmiş sonuçlar sırasıyla −158,49; −184,34 ve −135,39 USD'dir. Geliştirme ve doğrulama dönemlerinde de üç çiftin maliyet sonrası sonuçları negatiftir.

## Ne öğrendik?

Hedef kapanışı parasal kazanç anlamına gelmiyor. Bu örnekte hedef, fiyat ilişkisinin belirlenen Z aralığına dönmesi. Ertesi seans açılışından işlem, elde tutma, komisyon ve kayma birlikte hesaba katılınca sonuç zararlı. IVV–VOO testinde bütün kapanışlar hedef koşuluyla oluşmasına rağmen bütün net sonuçlar negatif.

Fiyat hareketi ve dağıtımların toplamı, varsayımsal açık/kapalı işlem fiyatlarında, gerçekleşmiş işlemler için masraflar öncesinde sırasıyla yaklaşık −1,24; −0,32 ve +2,01 USD'dir. Bunlar maliyetleri karşılayan bir ekonomik fark sunmuyor. Gerçekçi veri eksikleri bu sonucu kâr kanıtına çevirmeye izin vermez. İşlemsiz kalmanın modeldeki işlem PnL'si sıfırdır; bu sürüm o basit karşılaştırmayı da geçemedi.

Bu sonuç yalnız bu ürünler, günlük veri ve önceden sabitlenen kurallar hakkındadır. Ace'in stratejilerinin veya bütün ETF göreli değer yöntemlerinin başarısız olduğu çıkarılamaz. Eşikleri sonuca göre değiştirerek aynı geçmişi başarı hikâyesine çevirmeyeceğiz.

## Tamamlanan ve sonraki sınır

- Ücretsiz veri indirme, kalite engelleri ve ham veri arşivi.
- Önceden sabit kurallar; kapanış sinyali / sonraki açılış işlemi ayrımı.
- Temettü, ödünç, komisyon ve kayma muhasebesi; maliyet stresi.
- Dönem bazlı rapor, işlem günlüğü, günlük değerleme ve aylık kapanış sayaçları.
- İnternetsiz tekrar ve nedensellik/muhasebe/veri kontrol testleri.

**Bu sürüm terminalde otomatik ETF işlemine bağlanmamalı.** İleri araştırmaya geçilecekse önce veri kayıtları ihraççıyla uzlaştırılmalı ve işlem yapılabilir fiyat farkı için daha güçlü ekonomik gerekçe yazılmalıdır. Henüz böyle yeni bir strateji denenmedi. İlk başarısız deneme, kuralları ve sonuçlarıyla korunuyor.
