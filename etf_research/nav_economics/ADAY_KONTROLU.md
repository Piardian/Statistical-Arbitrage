# İnceleme adaylarının kontrolü — 8 Kasım 2026

19 aday tarihin kontrolü yapıldı. Sağlayıcının ayrı SPY prim/iskonto arşivi bunların yalnız 6'sını kapsıyor. Kalan 13 tarih için aynı arşivde karşılaştırma kaydı bulunmuyor. **Hiçbir aday, işlem yapılabilir yanlış fiyatlama olarak doğrulanmadı.** Bu, 19 adayın tamamının sahte olduğunun kanıtı da değildir.

## Kritik tanım farkı bulundu

Önceki ekonomik tarama, Yahoo kapanış fiyatını muhasebesel NAV ile karşılaştırıyor. SPY sağlayıcısı kendi prim/iskonto tanımında saat 16:00 alış/satış orta fiyatını ve 16:00 gösterge NAV'sini (INAV) kullandığını açıklıyor. Bu iki ölçüm aynı şey değildir. Yüzde birimi de sağlayıcının sayfasında açıkça belirtiliyor.

[Kaynak: SPY sağlayıcı sayfası, Fund Market Price ve Premium/Discount tanımları](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy).

| Tarih | Yahoo kapanışı / NAV'den SPY primi (bp) | Sağlayıcının SPY prim/iskontosu (bp) | İşlem fırsatı |
|---|---:|---:|---|
| 2025-04-03 | -17.36 | +0.41 | Doğrulanmadı |
| 2025-04-09 | +90.04 | -5.32 | Doğrulanmadı |
| 2025-04-30 | -11.37 | -14.88 | Doğrulanmadı |
| 2026-06-25 | +18.86 | +4.67 | Doğrulanmadı |
| 2026-06-26 | -49.08 | -46.83 | Doğrulanmadı |
| 2026-06-30 | -4.86 | -9.88 | Doğrulanmadı |

Örneğin 9 Nisan 2025'te iki ölçümün işareti bile farklı. Bu, farkın hangi payının gerçek ekonomik sapma, hangi payının fiyat/değer tanımı ve zamanlaması olduğunu incelemeden fırsat etiketi kullanamayacağımızı gösteriyor. Sağlayıcı serisi de alınabilir veya satılabilir fiyat değildir; bid/ask orta noktasıdır. Onu yeni işlem fiyatı yapıp tekrar kâr hesaplanmadı.

## Karar

Mevcut günlük NAV taramasının statüsü **araştırma ve veri teşhisi** olarak kalır. 19 gün artık doğrulanmış fırsat diye anlatılmamalı; incelenecek değerleme günleridir. Hiçbir otomatik emir veya yeni PnL üretilmedi. Önceki arşivler değiştirilmedi.

Bir sonraki teknik kabul şartı, aynı referans saatine ait NAV/INAV ve iki bacağın alınabilir-satılabilir fiyatlarını, değerlerin bize bilindiği zamanla birlikte ücretsiz olarak kaydedebilmektir. Bu kayıt sağlanamazsa bu ETF yolunda geçmişe dayalı yeni kâr hesabı veya emir entegrasyonu yapılmamalıdır. Yeni parametre araması bu veri eksiğini çözmez.

Veri: `20261108T011400443643Z`. Sayısal incelemenin tamamı `candidate_audit.csv` içinde.
