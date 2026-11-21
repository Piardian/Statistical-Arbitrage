# Ekonomik değer modeli: ilk sonuç

8 Kasım 2026. **Ücretsiz ihraççı NAV verilerine dayanan değerleme modülü kuruldu. İşlem yapılabilir edge henüz doğrulanmadı.** Bu çalışma kâr/zarar üreten bir backtest değildir. Önceki Z-skoru stratejisi ve terminal değiştirilmedi.

## Üç sorunun cevabı

**Neden ucuz veya pahalı?** SPY ve IVV'nin fiyatı, her fonun kendi ihraççısının yayımladığı NAV'ye göre değerlendirilir. Geçmiş fiyat ilişkisinden uzaklaşma tek başına ucuzluk ölçütü değildir. NAV/fiyat oranı yüksek bacak göreli ucuz kabul edilir.

**Farkı ne kapatabilir?** ETF payı yaratma/geri verme mekanizması, yetkili katılımcılar aracılığıyla fiyatı dayanak sepetle ilişkilendirir. Bu, yakınsama için ekonomik gerekçedir; bizim doğrudan NAV'den işlem hakkımızı, kesin kapanma tarihini veya kârı kanıtlamaz. [SEC açıklaması](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-24).

**Masraf sonrası ne kalıyor?** 10.000 USD brüt, eşit dolar long/short için iki fiyatın kendi NAV'sine geldiği şartlı senaryo hesaplanır. Varsayımsal toplam işlem ve üç günlük ödünç maliyeti yaklaşık 4,23 USD; 2 USD tamponla gerekli brüt fark 6,23 USD'dir. Bu hesap gerçek broker maliyetlerinin veya beklenen getirinin ölçümü değildir.

## Hesaplanan bulgular

- 2 Ocak 2018–5 Kasım 2026 arasında **2.224 ortak NAV/fiyat günü**.
- Temel maliyet varsayımında **19 inceleme adayı gün**. Bunların 11'i 2020'de. 2025'te 3, 2026'nın incelenen bölümünde 3 gün. Ardışık günler aynı olay olabilir; bunlar işlem sayısı değildir.
- İki kat maliyette **7 inceleme adayı gün**.
- Son ortak günde NAV'ye tam yakınsama varsayımındaki brüt çift farkı yalnız **0,25 USD**, yaklaşık maliyet **4,23 USD**. Ekonomik eşik geçilmiyor.
- İşlem yapılabilirliği kanıtlanmış sinyal **0**, gerçekleşmiş işlem **0**, gerçekleşmiş PnL **hesaplanmadı**. Bu sıfır kazanç ölçümü değildir; emir/dolum modeli uygulanmadığı için kâr yazılmamasıdır.

## Veri kontrolü ne gösterdi?

IVV sağlayıcısının 36 dağıtım tarihi ve tutarı eski fiyat kaynağıyla karşılaştırıldı. Yahoo'nun üç ondalık hassasiyetinde hepsi uyuştu. Azami daha hassas fark pay başına 0,000487 USD; bu farklar CSV'de korunuyor. Bu yalnız IVV dağıtım kontrolüdür, bütün fiyatların bağımsız doğrulandığı anlamına gelmez.

NAV ile kapanış takviminde üç eşleşmeyen tarih raporlandı: IVV'nin fiyat kaydı olmayan 29 ve 31 Mart 2024 NAV satırları; ayrıca SPY NAV dosyasında henüz bulunmayan 6 Kasım 2026. Eksik NAV ileri taşınmadı. SPY'nin yayımlanmış prim/iskonto serisiyle Yahoo kapanışından türetilen değer arasında da farklar var; sağlayıcı serisinin yüzde birimi varsayıldığında ortak karşılaştırmada medyan mutlak fark yaklaşık 0,82 baz puan. Bu seri modelin girdisi yapılmadı. Fiyat/saat/tanım uyumu otomatik olarak doğrulanmış sayılmadı.

IVV'nin XML dosyasında 8 geçersiz çıplak ampersand karakteri yalnız XML karakter kaçışı düzeyinde onarıldı; sayısal değerler değiştirilmedi ve orijinal dosya/hash korundu.

## Neden şu an işlem açmıyor?

Gün sonu NAV çoğunlukla kapanış fiyatından sonra öğrenilebilir. Mevcut dosyalarda her değerin ilk yayımlandığı ve revize edildiği zamanın arşivi yok. Kapanış fiyatının yanında aynı gün NAV yazması, o NAV'yi bilerek o fiyattan işlem yapılabildiğini göstermiyor. Eş zamanlı bid/ask ve miktarlar ile short erişimi de doğrulanmadı. Bu yüzden bütün günlük satırlarda `actionable=false`, `executed=false`.

19 tarihin varlığı edge kanıtı değildir. Bu adaylar önce veri/tanım/saat ve gerçek işlem maliyeti açısından incelenmelidir. Yalnız büyük görünen günleri seçip geçmişte kazanılmış işlem diye kaydetmek yapılmadı.

## Karar

Ekonomik referans artık tanımlı; ücretsiz veri erişimi ve aday taraması çalışıyor. Sıradaki zorunlu kanıt, NAV bilindikten sonra senkron alınabilir/satılabilir fiyatlarda maliyet üstü farkın hâlâ bulunmasıdır. Mevcut arşiv bu kanıtı vermiyor. Bu eksik çözülmeden yeni bir kârlılık testi veya otomatik emir bağlantısı yapılması desteklenmiyor. Ücretli veriye geçiş yapılmadı; ücretsiz veriyle doğrulanamayan bölüm açıkça eksik bırakıldı.
