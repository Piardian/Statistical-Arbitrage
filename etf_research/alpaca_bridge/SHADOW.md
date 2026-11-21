# Ücretsiz ETF çiftleri için deneysel yerel gölge motoru

9 Kasım 2026'da kullanıcının ETF tarafını gölge işlem aşamasına taşıma isteği üzerine eklendi ve etkinleştirildi; 13 Kasım'da SPY–IVV'ye ek olarak SPY–VOO, IVV–VOO ve QQQ–QQQM ayrı defterler olarak eklendi. **Bu, doğrulanmış NAV arbitrajı veya Ace'in kurum içi stratejisi değildir.** Aynı endeksi izleyen ürünlerin kısa dönem fiyat ilişkisinin maliyetli, ileriye dönük bir denemesidir. Önceki günlük Z-skoru testinin zararlı sonucu korunur; bu yeni model geçmişte kazandı diye sunulmaz. Her çift kendi 60 gözlemlik ısınmasını, maliyet kapısını ve PnL'sini ayrı tutar; geçmiş kayıtlar yeni çiftlere taşınmaz.

## Neler olur?

Motor açıkken, anahtarları önceden kaydedilmiş veri bağlantısından yalnız ücretsiz IEX kotasyonları alınır. Yerel defterde sanal giriş/çıkış, ücret ve sonuç saklanır. **Alpaca Paper panelinde emir görünmez**; Alpaca'nın paper emir API'si de çağrılmaz. Motorun yeri http://127.0.0.1:8767/ ekranındaki “Deneysel gölge işlemler” bölümüdür.

Alpaca'nın kendi paper ortamı da gerçek işlemden farklı dolum ve maliyet varsayımları içerir; bu yerel model bunlardan bağımsızdır. [Alpaca paper açıklaması](https://docs.alpaca.markets/us/docs/paper-trading).

## Sabitlenen model

- `shadow_rules.json`: kurallar; girişte tam kopyası ve hash sürümü her işlemde saklanır. Parametre taraması yapılmadı.
- Kapanış yerine canlı alış/satış orta fiyatlarının log oranı. Sinyal, yalnız **önceki 60** kabul edilmiş gözlemin ortalama ve örnek standart sapmasıyla hesaplanır. Bugünkü gözlem kendi modeline girmez. İşlemde ortalama ve sapma sabitlenir.
- Aynı fiyat olayı tekrar gelirse ısınma gözlemi artırılmaz. 30 saniyelik veri boşluğunda, yeni seansta veya süreç yeniden başladığında ısınma sıfırlanır. Geçmişteki eski fiyatlar modele yeni veri diye eklenmez.
- Giriş: 2 ≤ |Z| < 4. Pozitif Z'de SPY short / IVV long; negatifte tersi.
- En fazla 2.000 USD brüt sanal büyüklük. Tam hisse miktarları, yüzde 1 altında bacak notional uyumsuzluğu; şartlar sağlanamazsa giriş yok.
- Modele göre ortalamaya dönüşün şartlı getirisi; gözlenen iki yönlü spread, gidiş/dönüş ücret/kayma ve süreye bağlı short ödünç varsayımlarını en az 0,10 USD aşmalı. Bu **adil değer hesabı veya kazanç tahmini değildir**; yalnız maliyet filtresidir. Eşik geçmezse işlem sayacı artmaz.
- Normal ABD seansı dışında yeni giriş yok; 15.45 New York'tan sonra giriş engellenir, 15.55'te kapatma istenir. Hafta sonu veri isteği yapılmaz. Tam borsa tatil takvimi uygulanmış değildir; tatilde eski veri güncellik kontrolünden geçmez.

## Dolum ve risk

Her sanal emirde en az 1 saniye gecikme ve bu gecikmeden **sonra oluşmuş yeni kaynak kotasyonu** aranır. Veri yaklaşık 5 saniyelik aralıklarla istendiğinden gerçek model gecikmesi daha uzun olabilir. Long giriş ask, short giriş bid; kapanış karşı taraftan. Ek 0,25 bp olumsuz kayma ve her bacak/her gerçekleşmede 0,5 bp komisyon varsayılır. Short ödünç yıllık yüzde 3 ile modellenir. Bu maliyetler gerçek kullanıcı tarifesi veya ödünç uygunluğu kanıtı değildir.

İlgili kademedeki görünür miktar bacağın tamamını karşılamıyorsa o bacak dolmuş sayılmaz. Diğer bacak dolmuşsa tek bacak riski oluşur; 2 saniyelik unhedged tetikleyicisi bir sonraki veri gözleminde kapatma ister. Giriş süresi 15 saniye; hiç dolmayan denemeler kapanmış işlem sayılmaz. Aynı kademe içinde kısmi miktar yürütülmez; tam bacak dolumu şartı kullanılır. Dolumlar **koşullu top-of-book modelidir**; emir yönlendirme, gerçek sıra, iptal gecikmesi ve gerçek borsa dolumu kanıtlanmaz. IEX bütün ABD NBBO'su değildir.

Kapanış: |Z| ≤ 0,5 veya ortalama geçişi hedef; |Z| ≥ 4 fark stopu; tahmini tasfiye neti −1 USD altında zarar tetikleyicisi; en fazla 15 dakika süre. Günlük gerçekleşmiş net −5 USD'ye ulaşırsa yeni giriş durur. Bu değerler kesin zarar üst sınırı değildir; fiyat boşluğu, gecikme ve kısmi dolum nedeniyle aşılabilir. Hedef kapanışı da net kâr garantisi değildir. Yeniden girişten önce 5 dakika beklenir.

Eski/eksik veride hayalî kapanış yapılmaz. Kaynak boşluğu kaydedilir ve güncel eş zamanlı kotasyon geldiğinde çıkış denenir. Açık pozisyonun ekrandaki değeri son kabul edilen kotasyona aittir, yanındaki değerleme saatine bakılmalıdır. Süreç yeniden başlarsa mevcut sanal risk korunur ve önce kapatılmaya çalışılır. Geceye sarkan pozisyonda temettü/kurumsal işlem muhasebesi tamamlanmış sayılmaz; işlem `accounting_complete=false` olarak ayrılır ve uzlaştırma yapılmadan yeni giriş engellenir.

Alpaca'nın 3 Kasım 2025 itibarıyla uyguladığı miktar birimine göre hisse adedi kullanılır; 100 ile çarpılmaz. [Sağlayıcı değişiklik notu](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change).

## Takip

- `shadow.sqlite`: bağımsız SQLite defteri; açık risk, parametreler, tüm gerçekleşme olayları ve bütün kapanışlar kalıcıdır. API anahtarı içermez.
- `/api/shadow`: motor, ısınma, engel nedeni, aktif risk, tam/kısmi çift, net, aylık sayımlar ve son kapanışlar.
- `/api/shadow/export.csv`: bütün kapanmış işlem özetleri; ekrandaki son 50 kayıt sınırından bağımsız.
- Aylık kazanan/kaybeden, net USD ve hedef/stop/süre sayacı. Muhasebesi bekleyenler net kazanca katılmaz.
- Gölge düğmesinden durdurma, yeni girişleri kapatır; açık risk varsa taze fiyatla çıkış beklenir. “30 dakika veri kaydını durdur” düğmesi bu motoru durdurmaz.

Motor etkinliği kalıcıdır; sunucu yeniden açıldığında etkin motor veya kalmış pozisyon varsa veri işçisi devam eder. Bilgisayar ve yerel sunucu açık olmalıdır; Windows açılış görevi kurulmadı. Kod gerçek broker emri göndermez. Ücretli veri, abonelik veya sunucu eklenmedi.

## İlk kontrol ve kripto tarafı

26 test geçti: sonraki kotasyondan dolum, maliyet muhasebesi, tek bacak, veri boşluğu, yeniden başlatma, maliyet filtresi, ileriye bakmama ve gecelik muhasebe durumları dahil. Test işlemleri izole geçici veritabanlarındadır; canlı ileri defterine yazılmaz.

Bugünkü 17.30–18.00 IEX kaydında 300 örneğin 300'ü güncellik/iki bacağın saat uyumu koşulunu sağladı. Medyan bacak zaman farkı yaklaşık 0,033 saniye. Medyan spread SPY'de yaklaşık 0,80 bp, IVV'de 11,06 bp; bu daha geniş IVV kotasyonu fırsatların masrafa takılmasına neden olabilir. Bu kayıt gerçek dolum veya kârlılık kanıtı değildir.

Kripto sistemi 9 Kasım kontrolünde PAPER modunda, veri bağlantıları açık, otomatik giriş kapalıydı. Kalıcı raporda 145 deneme, 123 dolmayan, 22 kısmi giriş kapanışı, 0 tam çift ve yaklaşık −1,53 USD net vardı. Kripto motorunun kuralları veya etkinliği bu değişiklikle değiştirilmedi.
