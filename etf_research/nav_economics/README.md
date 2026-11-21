# NAV'ye dayalı ekonomik inceleme

Önceki Z-skoru paketinden bağımsız, emir üretmeyen ve tamamen ücretsiz bir veri/ekonomik fizibilite modülü. [MODEL.md](MODEL.md) modelin gerekçesini, denklemini ve eksik uygulama koşullarını açıklar. `protocol.json` toplu hesap öncesinde yazılmış sabit maliyet ve tampon varsayımlarını içerir. Bu paket bir backtest değildir.

Giriş: önceki paketin ham ve hash ile doğrulanmış Yahoo fiyat arşivi; fon sağlayıcılarının ücretsiz SPY NAV/prim-iskonto ve IVV NAV/dağıtım indirmeleri. Python standart kütüphanesi, mevcut `pandas`, `numpy`, `requests` yeterlidir; ücretli servis veya yeni Excel kütüphanesi kullanılmaz. Dosyaların makroları/formülleri çalıştırılmaz, yalnız veri okunur.

Workspace kökünden güncelleme:

```powershell
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\nav_economics\evaluate.py
```

Bu komut eski arşivlenmiş fiyatları değiştirmez; yalnız sağlayıcı dosyalarını yeniden indirir. İleri dönem canlı tarayıcı değildir. Fiyat ve NAV tarihleri uyuşmazsa günleri raporlar; eski NAV'yi yeni tarihe taşımadan yalnız ortak tarihleri inceler.

Son kaydedilen ihraççı dosyalarıyla internetsiz tekrar:

```powershell
$navSavedRun = (Get-Content .\outputs\etf_research\nav_economics\latest.json -Raw | ConvertFrom-Json).run
.\work\.venv\Scripts\python.exe -B .\outputs\etf_research\nav_economics\evaluate.py --issuer-cache $navSavedRun
```

Kontroller:

```powershell
.\work\.venv\Scripts\python.exe -B -m pytest .\outputs\etf_research\nav_economics\test_economics.py -q -p no:cacheprovider
```

`RAPOR.html` son tamamlanan çalışmanın ekranıdır. `runs/` her çalışmada ham dosyaları ve orijinal bildirimleri, kaynak URL'lerini, indirme zamanlarını, hash'leri, kod ve protokol kopyasını, günlük değerlemeleri ve yıllık inceleme adaylarını saklar. Ham dosyalar kişisel yerel araştırma içindir. Bu aşamada aylık TP/SL veya kazanılmış para sayacı üretilmez; ortada işlem modeliyle uygulanmış işlem yoktur. Eski paketin varsayımsal işlem sayaçları kendi klasöründe korunur.

Bir satırın maliyet eşiğini aşması, o gün alınıp satılabildiğini kanıtlamaz. `actionable` ve `executed` bütün satırlarda `false`; gerçekleşmiş PnL `null` değerindedir. NAV yayımlanma zamanı, senkron kotasyon, ödünç ve gerçek yakınsama/çıkış koşulları doğrulanmadan emir modülüne bağlanmaz.
