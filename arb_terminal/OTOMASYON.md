# Otomatik çift işlemi — PAPER

Terminal: **http://127.0.0.1:8766/**

## Performans ve aylık analiz

**http://127.0.0.1:8766/performance** adresindeki kalıcı rapor ekranında Bugün, Son 7 gün, Son 30 gün, Tüm geçmiş veya özel tarih seçilebilir. Terminaldeki “Performans” düğmesi de bu ekranı açar.

- Kazanan işlemlerden toplam kazanç, kaybedenlerden toplam kayıp ve maliyet sonrası net sonuç.
- Kazanan/kaybeden/başa baş sayısı ve oranı; dolmayan denemeler ayrı.
- TP/hedef, stop, süre, kısmi dolum/hedge, veri kesintisi, kullanıcı, funding ve yeniden başlatma kapanışları ayrı.
- Tam iki bacağı dolmuş çift sayısı ve kısmi giriş sayısı ayrı; kısmi girişlerin maliyetleri net sonuca dahildir.
- Gün ve çift bazında sonuçlar, kapanmış PnL eğrisi, ortalama işlem ve ücretler.
- Sayfalı tam geçmiş ve seçilen dönemin bütün kayıtlarını içeren CSV; son 100 kayıt sınırı yok.
- Yeni işlemdeki kuralların kopyası ve kural sürümü kaydedilir. Önceki sürüm bilgisi olmayan kayıtlar “Önceki kayıtlar” olarak kalır; geçmişe varsayımsal parametre yazılmaz.

Hedefe göre kapanmak ile net kârlı kapanmak aynı değildir. Ücret nedeniyle zararlı hedef kapanışı olabilir. Funding/muhasebe hesabı eksikse nihai net toplam tamamlanmış gösterilmez.

Kalıcı veritabanına ek olarak terminal çalışırken günlük yerel SQLite yedeği `work/arb_terminal/backups/` altında oluşturulur. İşlem geçmişi tarayıcı kapanınca silinmez. Kalp atımı ve süreç başlangıç/duruş olayları da kayda girer. Bu, bilgisayar kapalıyken işlem yapıldığı anlamına gelmez; yeni işlem üretmek için bilgisayar, internet, terminal ve otomasyon açık olmalıdır.

Performans kontrolleri:

```powershell
& .\work\.venv\Scripts\python.exe -B -m pytest .\outputs\arb_terminal\test_terminal.py .\outputs\arb_terminal\test_automation.py .\outputs\arb_terminal\test_performance.py -q -p no:cacheprovider
```

Üstteki **“Otomasyonu başlat”** düğmesi şu döngüyü açar:

1. İzlenen çiftlerde |Z| en az 2, en fazla 4 altındaysa ve iki bacağın verisi güncelse aday seçilir.
2. Pozitif hedge oranına göre toplam 200 USD iki bacak arasında paylaştırılır. Örneğin β=1 ise yaklaşık 100 + 100 USD; β=2 ise yaklaşık 66,67 + 133,33 USD. Borsa miktar adımları nedeniyle küçük fark olabilir.
3. Negatif Z’de Y alış/X satış; pozitif Z’de Y satış/X alış yönünde iki pasif, post-only emir simüle edilir. Aynı anda yalnız bir çift yönetilir.
4. İki bacak dolarsa açık çift izlenir. Dolmazsa en fazla 10 saniye beklenir. Bacakların dolum oranı %10’dan fazla ayrışır ve bu durum 2 saniye sürerse emirler iptal edilip oluşan risk kapatılmaya çalışılır.
5. Fark 0,5 Z’ye yaklaşınca veya sıfırı geçince kapanış tetiklenir. Ayrıca 4 Z stop, 3 USD işlem zarar tetikleyicisi ve 30 dakika süre sınırı vardır.
6. Kapanan işlemin iki bacağı, ücretleri ve net sanal sonucu **“Otomatik işlemler”** sekmesine yazılır. Dolmayan girişler kârlı işlem sayılmaz.
7. Günlük net sanal zarar 10 USD’ye ulaşırsa yeni girişler durur. Bu ve işlem zararı eşikleri tetikleyicidir; veri kesintisi ve dolum koşulları nedeniyle kesin kayıp üst sınırı değildir.

Bu varsayımlar **kazandırdığı kanıtlanmış ayarlar değildir**. “Kurallar” düğmesinden otomasyon kapalıyken değiştirilebilir.

## Kullanım

- Ekranı yenile; **PAPER** modunda kal.
- Daha önce Space’e basılmışsa **“Emirleri yeniden aç”** düğmesiyle panik kilidini kaldır.
- **“Otomasyonu başlat”** düğmesine bas. Tarayıcı açık olmasa da yerel Python süreci çalıştığı sürece döngü devam eder.
- **“Durdur ve kapat”**, yeni girişleri durdurur, bekleyen otomatik emirleri iptal eder ve varsa otomatik çifti kapatmaya çalışır. Veri yoksa kapanış beklenir; pozisyon hayali fiyattan kapalı sayılmaz.
- **Space**, hem manuel hem otomatik işlemlere panik komutudur. Yeniden giriş kendiliğinden açılmaz.

Manuel W/S işlemleri ve otomatik işlemler **ayrı sanal hesaplarda** tutulur. Üst çubuktaki normal oturum PnL’si manuel hesaba; otomasyon çubuğundaki günlük PnL otomatik hesaba aittir. Otomatik çiftin iki bacağını normal “Pozisyonlar” sekmesinde arama; “Otomatik işlemler” sekmesine bak.

Bilgisayar veya süreç yeniden başlatılırsa yeni otomatik girişler kapalı başlar. Önceki otomatik pozisyon kalmışsa güncel veri geldiğinde kapatılmaya çalışılır. Manuel panik kilidi yeniden başlatmada korunur. Bu sürüm Windows açılış görevine eklenmemiştir.

## İşleyişin sınırları

- Otomasyonun **canlı emir modu yoktur**; hesap anahtarı kullanmaz. Mevcut manuel LIVE bağlantısı ayrı kalır ve otomasyon çalışırken mod değiştirilemez.
- RVOL alarmı izlenir, fakat hacim artışı tek başına yön söylemediğinden otomatik emir başlatmaz.
- Eşbütünleşme, kârlılık veya geçmiş araştırma filtresi bu tarayıcı otomasyonuna giriş kapısı yapılmadı. Bu yüzden model sapması, doğrulanmış yatırım fırsatı sayılmaz.
- Pozisyon açıkken girişteki model sabitlenir. Tarayıcı modeli yenilense de çıkış hesabı eski, sabit modelden yapılır. Pozisyon miktarları da otomatik yeniden dengelenmez.
- Aynı sapmaya sürekli yeniden girilmez: kapanıştan sonra en az 5 dakika ve sinyalin giriş eşiğinin içine dönmesi beklenir.
- Modelde β negatif/çok uçsa, minimum emir tutarı sağlanmıyorsa veya miktar yuvarlama hedge oranını %5’ten fazla bozuyorsa çift açılmaz. Otomasyon durum yazısının üzerine gelince engellenme nedenleri görülebilir.
- Maker dolumları görünür kuyruk ve gerçekleşen agresör işlemlerinden simüle edilir; fiyatın değmesi yeterli değildir. Bu gerçek borsa kuyruk sırasının garantisi değildir.
- Normal kapanışlar 150ms gecikme sonrasındaki yeni kotasyonu bekler. Görünür kademeler yetmezse kısmi kapanış kalır ve tekrar denenir. Bekleyen pasif emir iptali simülasyonda anlıktır; gerçek iptal gecikmesi tam modellenmez.
- Varsayımsal ücretler: maker 2bp, taker 5bp. Fiyat farkı dolumlarda yer alır. Gerçek kişisel ücret tarifesi, piyasa etkisi ve likidasyon motoru modellenmez.
- Funding saatine yakın yeni işlem açılmaz; açık çift funding öncesinde kapatılmaya çalışılır. Veri kesintisi nedeniyle ödeme saati aşılırsa gerçekleşmiş funding kaydıyla hesap uzlaştırılır. Ödeme fiyatı/kaydı eksikse net sonuç **bekleniyor** olarak gösterilir ve yeni otomatik giriş açılmaz.

Kod: `auto_trader.py`; yerel kalıcı durum ve işlem defteri: workspace altındaki `work/arb_terminal/terminal.sqlite`. API anahtarları bu dosyada tutulmaz.

## Kontroller

Workspace kökünden:

```powershell
& .\work\.venv\Scripts\python.exe -B -m pytest .\outputs\arb_terminal\test_terminal.py .\outputs\arb_terminal\test_automation.py -q -p no:cacheprovider
```

Sentetik kontrol sonuçları gerçek piyasa kârlılığı veya gerçek emir dolumu kanıtı değildir.
