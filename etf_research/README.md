# Ücretsiz ETF araştırma paketi

Bu paket yerelde çalışır; ücretli veri, sunucu, abonelik, hesap anahtarı veya emir bağlantısı kullanmaz. İnternet, elektrik ve mevcut bilgisayar dışındaki bir hizmet için ödeme gerektirmez. Yahoo arayüzü resmî bir API garantisi vermez; erişim kesilirse ücretli kaynağa kendiliğinden geçmez. Ham veri yerelde saklandığından araştırma internet olmadan da tekrarlanabilir.

**İlk bulgu:** Sabitlenen günlük SPY/IVV/VOO modeli maliyet sonrası pozitif sonuç üretmedi. Bu modelin terminalde otomatik ETF işlemine çevrilmesi desteklenmiyor. Araştırma altyapısı tamamlandı; kârlılık kanıtı bulunmadı.

- `SONUC.md`: kısa sonuç ve sınırlar.
- `RAPOR.html`: son tamamlanan çalışmanın tablo ekranına bağlantı.
- `KURALLAR.md` ve `protocol.json`: önceden yazılmış kurallar.
- `runs/`: değiştirilmeden tutulan çalışma klasörleri; ham veri, kaynaklar, hash'ler, kod kopyası ve CSV kayıtları.
- `latest.json`: son tamamlanan çalışmanın yolu. Başarısız yeni çalıştırma eski başarılı sonucu silmez; ilgili klasörde `BLOCKED.json` oluşturur.

## Çalıştırma

Workspace kökünden mevcut Python ortamıyla:

```powershell
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\research.py
```

Son kaydedilen ham veriyle internetsiz tekrar:

```powershell
$etfSavedRun = (Get-Content .\outputs\etf_research\latest.json -Raw | ConvertFrom-Json).run
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\research.py --from-run $etfSavedRun
```

Kontroller:

```powershell
.\work\.venv\Scripts\python.exe -B -m pytest .\outputs\etf_research\test_research.py -q -p no:cacheprovider
```

Yeni ortam için gerekli ücretsiz paketler: `numpy`, `pandas`, `requests`; test için `pytest`. Mevcut çalışma ortamında bunlar zaten mevcut.

## Sayaçların anlamı

`monthly.csv` her çift, dönem ve maliyet varsayımı için aylık kapanış sayısı, kazanan/kaybeden, hedef, stop, zaman çıkışı ve net sonucu içerir. Bunlar **geçmiş veride modellenen işlemlerdir**; canlı paper akışı henüz bağlanmadı. İşlemsiz aylar CSV'de satır üretmez, sıfır işlem olarak yorumlanabilir; tarihsel veri kapsamındaki bir boşlukla karıştırılmamalıdır.

`spread_target`, Z-skoru çıkış koşuludur; parasal kâr garantisi değildir. `spread_stop` da kesin dolar kayıp sınırı değildir. Açık işlemler ve bekleyen sinyaller `summary.json` içinde ayrıca gösterilir. `trades.csv` bacak miktarları, giriş/çıkış fiyatları, tarihler, dağıtım, komisyon, kayma, ödünç ve net sonucu saklar. Günlük açık pozisyon değerleri `equity.csv` içindedir; çıkış maliyet rezervi bu değerlerde bulunmaz.

Kuralların geliştirme/doğrulama/test dönemlerinde sonuçları ayrı tutulur. Test sonuçları görüldüğünden bu dönemler bundan sonra gerçek anlamda dokunulmamış holdout diye sunulamaz. Yeni bir hipotez gerekirse ayrı sürüm ve yeni ileri veri gerekir; bu başarısız deneme kayıttan kaldırılmaz.
