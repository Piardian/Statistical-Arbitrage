# Ace Trading: kamuya açık strateji araştırması

Araştırma tarihi: 8 Kasım 2026. Kapsam: İstanbul'daki kurum içi trader programı. Bu belge bir strateji araştırmasıdır; çalışan otomasyonun kurallarını değiştirmez.

## Sonuç ve önceki değerlendirmenin güncellenmesi

Ace'in strateji aileleri hakkında doğrudan kendi açıklaması bulundu. Önceki karşılaştırmadaki yalnızca genel program bilgisine ulaşılabildiği yönündeki değerlendirme bu yeni kanıtla genişletilmelidir. Ancak strateji ailesinin açıklanması, eksiksiz işlem kurallarının veya kârlılığın yayımlanması anlamına gelmez.

## Doğrudan doğrulananlar

Ace, tek bir ortak işlem reçetesi kullanmadığını; pozisyonların dakikalardan haftalara uzanabildiğini söylüyor. Dört örnek veriyor:

| Açıklanan aile | Kamuya açık mekanizma |
|---|---|
| Spread trading | Düşük hacimli ürünlerde fiyat uyuşmazlıkları |
| Fundamental laggards | Getiri, kredi notu ve piyasa koşullarıyla geride kalan ürünlerin değerlendirilmesi |
| Mean reversion | Net varlık değerinden (NAV) fiyat sapmaları |
| Long/short arbitrage | Benzer ürünlerin göreli yanlış fiyatlanması |

Kaynak: [Ace'in kendi strateji paylaşımı](https://www.linkedin.com/posts/acetrading_examples-of-trading-strategies-ace-trading-activity-7479807078480601088-M7G4).

Başka bir şirket paylaşımı eğitim alanları arasında sabit getirili araçları, ETF'leri ve varantları sayıyor; doğrudan Türkiye sitesine bağlantı veriyor. [Ace'in eğitim açıklaması](https://www.linkedin.com/posts/acetrading_ace-trading-follow-your-passion-activity-7218952359857557504-xjII).

Türkiye sitesi NYSE, NASDAQ ve AMEX'teki hisse, opsiyon ve ETF faaliyetlerini; kendi sermayesiyle işlem ve çalışanlara kurum içi eğitim modelini açıklıyor. [Resmî şirket sayfası](https://acetrade.com.tr/tr/about-us-tr/).

İlişkili AceTrade kariyer sayfası Hammer Pro'dan söz ediyor. Bu, İstanbul'daki her trader'ın aynı terminali veya aynı kuralları kullandığını kanıtlamaz. Takion/Sterling kullandıklarına ilişkin bir doğrulama elde edilmedi. [Kariyer sayfası](https://www.acetrade.com/career.html).

## Açıklanmayan kritik kurallar

- İşlem yapılan semboller ve eşleştirme evreni.
- Adil değer hesabı, sapma eşiği ve sinyal süresi.
- Hedge oranı, pozisyon büyüklüğü, portföy yoğunlaşma sınırı.
- Giriş, kâr alma, zarar kesme ve zaman aşımı koşulları.
- Pasif/agresif emir seçimi, yönlendirme ve tek bacağın dolmasına müdahale.
- Açığa satış bulunabilirliği, ödünç maliyeti ve kurumun komisyon anlaşmaları.
- Maliyet sonrası doğrulanmış işlem geçmişi ve strateji bazında performans.

Araştırmada bunları içeren doğrulanabilir bir eğitim kılavuzu bulunmadı. Rastgele eşikler eklemek Ace'in kuralını bulmak sayılmaz.

## Mevcut sistemle fark: mühendislik değerlendirmesi

Yereldeki terminal kripto perpetual ürünlerini ve geçmiş fiyat ilişkisine dayalı Z-skorunu kullanıyor. NAV, kredi notu ve menkul kıymetlerin sözleşmesel özellikleriyle adil değer hesaplayan bir modülü yok. DOM, tape, kısayol ve performans günlüğünün bulunması ekonomik işlem mantığını aynı yapmaz.

Bu nedenle mevcut terminal bir yazılım altyapısı ve ayrı bir kripto hipotezi olarak değerlendirilebilir. Ace'in yayımladığı örneklere eşdeğer veya kârlı bir model olarak tanımlanmamalıdır. Önceki performans anlık görüntüsü tarihsel kayıttır; bu araştırmada yeniden ölçülmedi.

## Kaynaklara dayanarak tasarlanabilecek model — bizim tasarımımız

Aşağıdaki taslak Ace'in gizli kuralları değildir. Bir göreli değer araştırmasını sınanabilir hale getirmek için önerilen mühendislik yoludur:

1. **Ürün tanımı:** Aynı ekonomik riski neden taşıdığı açıklanabilen bir ürün grubu seçilir. Yalnızca geçmiş korelasyon yeterli gerekçe kabul edilmez. Sabit getirili araçlarda sözleşme koşulları; fonlarda değerleme ve işlem yapısı incelenir. Preferred share, baby bond veya kapalı uçlu fon kullanımı bu kaynaklarla Ace adına doğrulanmış değildir.
2. **Veri:** Zamanı doğrulanmış alış/satış fiyatları, işlem ve derinlik verileri, kurumsal işlemler, dağıtımlar ve varsa yayımlandığı an bilinen NAV saklanır. Sonradan öğrenilen günlük değerler geçmişe taşınmaz.
3. **Adil değer ve hedge:** İlişkinin ekonomik gerekçesine uygun, yalnızca o anda bilinen girdilerle hesaplanan bir model kurulur. Eşleştirme ve parametreler test döneminden önce sabitlenir.
4. **İşlem yapılabilir fark:** Gösterge fiyat farkı yerine gerçekten alınabilecek/satılabilecek kademelerden hareket edilir. Komisyon, spread, kayma, ödünç/finansman ve hedge maliyetleri hesaba katılır.
5. **Gerçekçi dolum:** Pasif emrin fiyata dokunması dolduğu anlamına gelmez. Kuyruk, kısmi dolum, gecikme ve tek bacak riski modellenir. Yalnız OHLC mumları bu mekanizmanın dolum kalitesini doğrulamaz.
6. **Ölçüm:** Geliştirme verisinden ayrı dönem ve ardından ileriye dönük paper gözlem kullanılır. Toplam net sonuç, iki bacağın birlikte dolması, kapanış nedenleri, maksimum düşüş ve maliyet hassasiyeti raporlanır. Zarar eden denemeler kayıttan çıkarılmaz.

Bu çalışma için henüz doğrulanmış ABD piyasası veri kaynağı, tarihsel derinlik arşivi veya açığa satış erişimi teyit edilmiş değildir. Bu belge bir backtestin yapıldığını ya da edge bulunduğunu iddia etmez.

## Pratik karar

Doğru hedef, görsel olarak bir prop masasını taklit etmekten önce kaynaklarda açıklanan ekonomik mekanizmayı modellemektir. Var olan sayaç ve işlem günlüğü yeniden kullanılabilir; fiyatlama, ürün verisi ve dolum modeli ayrıca kurulmalıdır. Kamuya açık kanıt strateji ailelerini destekliyor; eksiksiz Ace reçetesini ve kârlılığı desteklemiyor.
