# İlk kurulum ve doğrulama sonucu

Gözlem: 07.11.2026 20:39:51 Türkiye saati.

**Altyapı kuruldu ve gerçek veriyle çalıştı. Mevcut dört çiftin hiçbiri formasyon kapısını geçmedi. Kanıtlanmış edge veya canlı işlem yok.**

## Formasyon

Yedi sembolün her birinde ortak zaman aralığında 10.080 eksiksiz kapanmış 1 dakikalık mum doğrulandı. Formasyon yalnızca model seçimi içindir; bundan geçmiş kâr raporu üretilmedi.

| Çift (Y–X) | Engle–Granger p | Log β | Tahmini yarı ömür (dk) | Karar |
|---|---:|---:|---:|---|
| ARB-OP | 0.4080 | -0.016 | 692.4 | Reddedildi |
| APT-SUI | 0.1257 | 0.851 | 314.1 | Reddedildi |
| ETH-SOL | 0.5357 | 0.708 | 1785.3 | Reddedildi |
| BTC-ETH | 0.5895 | 0.679 | 840.4 | Reddedildi |

Hiçbiri düzeltilmemiş %5 eşiğini bile geçmedi; dört test üzerinde Holm düzeltmesi de hiçbir çifti kabul etmedi. ARB–OP ayrıca negatif β, ETH–SOL ve BTC–ETH uzun yarı ömür nedeniyle temel kapıda kaldı. Bu, bu formasyon kesiti ve bu kurallar için sonuçtur; strateji ailesinin tümünü reddetmez. İki yakın formasyon dosyası oluşturuldu; örtüşen tarihleri bağımsız kanıt sayılmıyor. Ekonomik kurallar değiştirilmedi.

## Doğrulama

- Son kaynak sürümünde **15 test geçti**: gecikme, ileri kotasyon zorunluluğu, iki bacaklı muhasebe, kuyrukta kısmi dolum, sonradan gelen işlem verisini doluma saymama, veri boşluğu, formasyon reddini aşamama, ortak kotasyon miktarını tekrar tüketmeme, funding işareti, eksik funding kapısı ve aynı dolumlarda gider stresi.
- Gerçek veri denemesi: **129.4 saniye**, **98,545 olay kaydı**, 40.480 BBO, 6.505 uygulanmış depth güncellemesi, 1.170 toplulaştırılmış işlem, 7 REST defter snapshotı. Olay sayısı ham mesaj ve türetilmiş kayıtları içerir; bağımsız piyasa olayı veya istatistiksel örneklem sayısı değildir.
- Yedi yerel defter geçerli kuruldu. Denemede sıra boşluğu/bağlantı kopması kaydedilmedi. Başlangıçtaki ısınma ve kısa kotasyon eskimeleri sinyal kapısında engellendi.
- Dört karşılaştırma kolunun hepsinde **0 işlem giriş denemesi ve 0 kapanmış çift işlemi**. Sıfır PnL, strateji başarısı değildir; istatistiksel kapı işlem açtırmadı.
- Replay raporu `INSUFFICIENT_FORWARD_DATA_NO_EDGE_CLAIM` durumunda. Gerçek paper/broker dolumları yok; işlem davranışı sentetik testlerle sınandı, gerçek piyasada dolum doğrulanmadı.

## Şu anki çalışma

Daha uzun salt okunur kayıt başladı. Bu rapor yazılırken durum `RECORDING_READ_ONLY`; 7/7 defter geçerli. En fazla 24 saat, 512 MiB sıkıştırılmış kayıt veya disk alt sınırına kadar çalışır; yeniden başlatmada otomatik devam etmez. Sabit model 24 saat sonra yeni sinyal vermez. İlk hız kısa denemeye benzerse veri boyutu sınırı 24 saatten önce dolabilir.

Bu, 8 haftalık kesintisiz işletim kurulmuş veya gelecek rapor otomasyonu tanımlanmış anlamına gelmez. Uzun oturum kapanınca replay ayrıca çalıştırılabilir. Mevcut dört çift için eşik gevşetilmedi, alternatif çift/parametre taraması yapılmadı.

- [Kullanım ve yöntem](README.md)
- [Dondurulmuş güncel model](runs/20261107T173723Z_formation/models.json)
- [Formasyon protokolü](runs/20261107T173723Z_formation/protocol.json)
- [İlk gerçek kayıt denetimi](runs/20261107T173449Z_forward/capture_audit.json)
- [İlk gerçek replay](runs/20261107T173449Z_forward/replay_report.json)
- [Uzun oturumun güncel durumu](runs/20261107T173846Z_forward/status.json)
- [Arka plan süreç bilgisi](background_process.json)

## Durdurma ve sonraki adım

Workspace kökünden temiz kapatma:

```powershell
& .\outputs\statarb_lab\stop_recording.ps1
```

`final_status.json` geldikten sonra:

```powershell
& .\outputs\statarb_lab\run_research.ps1 -Action replay
```

Sonraki değerlendirme aynı dondurulmuş evren ve kurallarla yeni zaman kesitini izlemektir. Aday oluşursa maliyetli forward işlem örneklemi biriktirilir. Akış filtresinin spread tabanına ve pasif uygulamanın takere katkısı, kapanmış örneklem olmadan hükme bağlanmaz. Gerçek kuyruk, lot/marj ve kişisel ücretler doğrulanmadan canlıya geçiş yok.
