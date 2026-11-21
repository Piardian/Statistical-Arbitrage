# Fiyat farkının ekonomik karşılığı — NAV fizibilitesi

Bu model Ace'in kurum içi reçetesi değildir. Önceki Z-skoru testinden ayrı, sonuçları başarısız eski kuralları değiştirmeyen bir araştırmadır. Ücretli veri veya hizmet yoktur.

## Neyi ucuz veya pahalı sayıyoruz?

İlk pilot yine SPY ve IVV'dir. Referans artık geçmiş fiyat oranı değil, her fonun kendi ihraççısının yayımladığı pay başına net varlık değeridir (NAV). Gün sonu kapanış / aynı tarih NAV oranı prim veya iskontoyu gösterir. Farklı fiyat seviyelerindeki iki fonun nominal fiyatını birbirine eşitlemeyiz.

Her bacakta 5.000 varsayımsal USD kullanılır. NAV/fiyat oranı yüksek fon göreli ucuz, düşük fon göreli pahalı kabul edilir. NAV'ler sabit tutulup iki fiyatın kendi NAV'sine gelmesi varsayımında çiftin brüt farkı:

`5.000 × |NAV_SPY / Close_SPY − NAV_IVV / Close_IVV|`

Bu bir gerçekleşmiş kazanç, beklenen getiri tahmini veya kesin üst sınır değildir. NAV değişebilir, primler kalıcı olabilir, pozisyon iki fonun farklı risklerini taşır. İki bacağın kendi NAV'sine kapanması şartlı bir değerleme senaryosudur.

## Farkı ne kapatabilir?

ETF yapısında yetkili katılımcıların fon payı yaratma/geri verme işlemleri fiyatı dayanak sepetle ilişkilendiren ekonomik mekanizmadır. Bu baskı yakınsamayı destekleyebilir; bize belirli bir tarihte veya kazançla çıkış hakkı vermez. Bireysel yatırımcı olarak NAV'den doğrudan geri ödeme yapabildiğimiz varsayılmaz.

Kaynak: [SEC / Investor.gov — ETF yapısı ve yetkili katılımcılar](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-24).

## Masrafı aşıyor mu?

Protokol, toplu sonuçlar hesaplanmadan sabitlenmiştir. Üç takvim günü ödünç varsayımı, bacak ve işlem başına 0,5 bp komisyon ve 1 bp olumsuz gerçekleşme maliyeti kullanılır. 10.000 USD brüt büyüklükte giriş ve çıkış toplam gideri yaklaşık 3 USD, üç günlük short ödünç yaklaşık 1,23 USD'dir. Temel örnekte 2 USD ek tampon için şartlı brüt farkın yaklaşık 6,23 USD'yi aşması gerekir. Maliyetler iki katıyla da gösterilir.

Bunlar kişisel broker tarifesi, gerçek spread veya gerçek ödünç fiyatı değildir. Temettü ve diğer nakit akımları gerçekleşmiş bir işlem defterine çevrilmediği için bu değerlendirmede PnL hesaplanmaz. Vergi ve nakit faizi de bu yaklaşık eşikte bulunmaz. Eşiği geçmek yalnızca inceleme adayıdır.

## İşlem emrine dönüşme şartları

Bir tarihte bütün bu koşullar sağlanmadan model işlem sinyali vermez:

1. NAV'nin yayımlandığı an ve o anda bilinen sürümü doğrulanmalı.
2. İki bacağın aynı andaki alınabilir/satılabilir kotasyonu ve yeterli miktarı bulunmalı.
3. NAV'nin referans saatiyle kotasyonun saati uyumlu olmalı. Eski gün NAV'si yeni gün fiyatına doğrudan taşınmamalı.
4. Short ödünç erişimi, ücretler, dağıtım yükümlülükleri ve hedge riski doğrulanmalı.
5. Bekleme süresi ve olumsuz senaryo için ayrı risk kuralı, önceki sonuçları seçerek iyileştirmeden yazılmalı.

Mevcut ücretsiz tarihsel dosyalarda ilk iki koşul kanıtlanmış değildir. Bu nedenle **bütün satırlarda `actionable=false`, `executed=false`; hiçbir tarihsel kâr yazılmaz.** Gün sonu fiyat ve gün sonu NAV aynı tabloda bulunuyor diye ikisinin de kapanış emrinden önce bilindiği kabul edilmez. Ertesi açılışa geçmek de aradaki değer değişimini ortadan kaldırmaz.

## Kaynak ve kalite

- [SPY sağlayıcı sayfası](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy): NAV ve prim/iskonto geçmişi dosyaları.
- [IVV sağlayıcı sayfası](https://www.ishares.com/us/products/239726/ishares-core-sp-500-etf): tarihsel NAV ve dağıtımlar içeren veri indirmesi.
- Önceki araştırmanın Yahoo ham fiyat arşivi kullanılır; yeni fiyat geçmişi indirilmez veya eski test değiştirilmez.

Ham ihraççı dosyaları özgün bildirimleriyle kişisel yerel araştırmada saklanır. XML biçimindeki IVV dosyasında geçersiz çıplak `&` karakterleri varsa yalnız XML karakter kaçışı onarılır; orijinal byte'lar ve hash korunur, onarım sayısı raporlanır. Sayısal veriler onarılmaz.

İki NAV kaynağının tarih kapsamları eşit varsayılmaz; eşleştirilmeyen günler listelenir. IVV dağıtım tarih/tutarları eski Yahoo kaydıyla ayrıca karşılaştırılır. SPY'nin sağlayıcı prim/iskontosuyla Yahoo kapanışından hesaplanan değer arasındaki fark da tanım/saat uyumu kontrolüdür; otomatik olarak düzeltilmez. Bağımsız piyasa fiyatı doğrulaması tamamlandı denmez.
