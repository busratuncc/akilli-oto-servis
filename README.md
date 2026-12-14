# Akıllı Oto Servis

Türkçe servis anlatımlarını iş emirlerine dönüştüren, atölye sürecini izleyen, OBD-II kodlarını kaydeden ve geçmiş vakalarda arama yapan servis yönetim uygulaması.

## Mevcut uygulama (v1.5)

- Atölye özetlerini ve iş emri dağılımını gösteren dashboard
- Anonim kodla araç kaydı ve araç servis geçmişi
- Taslak, inceleme, onarım, parça bekleme ve tamamlanma durumlarına sahip iş emirleri
- İş emri durumunu değiştirme ve usta onayı verme
- Bir iş emrine birden fazla OBD-II kodu ekleme
- Yaygın OBD-II kodları için yerel açıklama bilgi tabanı
- Türkçe anlatımdan kilometre, belirti, yapılan işlem ve OBD-II kodu çıkarma
- İlk asistan taslağıyla usta onaylı alanları karşılaştırma, tarihli onay geçmişi ve CSV dışa aktarma
- İş emrindeki OBD-II kodundan aynı araca ait geçmiş vakaları açma
- Önce/sonra fotoğrafları, kontrol maddesine bağlama ve müşteriye seçili fotoğrafları gösterme
- E-posta adresine bağlı ekip davetleri ile işletme sahibi, usta ve servis danışmanı erişimleri
- Anahtar kelime ve OBD-II koduyla geçmiş vaka arama
- Yapay zekâ çıktısı ve usta onayı için araştırma izi
- Tarayıcıdan ses kaydı ve yerel `faster-whisper` ile Türkçe transkripsiyon
- Sessiz ve gürültülü kayıtlar için kelime/karakter hata oranı, OBD-II eşleşmeleri ve usta düzeltmelerini inceleme
- `multilingual-e5-small` ve pgvector ile Türkçe anlamsal/hibrit vaka araması
- Cosine benzerliği için HNSW vektör indeksi
- Ad-soyad, işletme, e-posta, ülke kodu ve telefonla kullanıcı kaydı
- Zorunlu gizlilik aydınlatması ve kullanım şartları onayı
- Geliştirme ortamında `111111` yerel koduyla giriş ve sunucu taraflı oturum
- Kalıcı açık/koyu tema seçimi
- Türkçe ve İngilizce arayüz seçimi
- Araçlar, iş emirleri, dashboard ve vaka aramaları için hesap bazlı veri izolasyonu
- Profil/iletişim tercihi güncelleme ekranı
- Giriş, profil, araç ve iş emri değişiklikleri için denetim kaydı
- İş emrinden parça, işçilik ve diğer kalemlerle fatura oluşturma
- Sunucu tarafında hassas ondalık hesaplama, indirim ve KDV kontrolü
- Nakit, harici POS, banka havalesi ve diğer yöntemlerle kısmi/tam ödeme takibi
- Faturalanan, tahsil edilen, bekleyen ve vadesi geçen tutar özeti
- Fazla ödemeyi engelleyen bakiye kontrolü ve eşzamanlı tahsilat kilidi
- Fatura ve ödeme hareketleri için hesap bazlı veri izolasyonu ve denetim kaydı
- Test kartı formu, rastgele temalı yerel test bankası ve 3D Secure doğrulama akışı
- `123456` başarılı kodu, hatalı kod/deneme sınırı, süre aşımı ve çift tahsilat koruması
- Tam kart numarası, son kullanma tarihi ve CVV'yi backend'e göndermeyen güvenli demo mimarisi
- Usta onaylı vakalardan bağımsız test sorguları oluşturulan AI değerlendirme veri seti
- Anahtar kelime, semantik ve hibrit arama için Hit@K, MRR ve gecikme karşılaştırması
- Deney geçmişi, sorgu bazlı beklenen sıra ve en iyi yöntem özeti
- Yalnızca onaylı vakalardan kanıt, güven düzeyi ve sınırlama gösteren karar desteği
- Hesaba özel parça kartları, stok kodu, kategori, marka, birim ve fiyat yönetimi
- Manuel stok giriş/çıkışı, hareket geçmişi ve kritik stok uyarıları
- Stok maliyet değeri, stokta olmayan ve kritik seviyedeki parça özetleri
- Faturada stoktan parça seçimi, otomatik açıklama/fiyat doldurma ve güvenli stok düşümü
- Yetersiz veya eksi stok girişimini engelleyen sunucu taraflı kontrol ve işlem kilidi
- Haftalık randevu takvimi, servis türü ve randevu durum yönetimi
- Hesaba özel usta kayıtları, uzmanlık, telefon, aktiflik ve haftalık kapasite yönetimi
- Randevu ve iş emirlerinde ortak usta kimliğiyle tutarlı atama
- Aynı ustaya çakışan aktif randevu atanmasını engelleyen sunucu taraflı kontrol
- Yedi günlük planlanan saat, kapasite doluluk oranı ve uygun/yoğun/aşırı yüklü durumu
- Usta başına aktif iş emri ile atanmamış randevu/iş yükü özeti
- İş emirlerinde tahmini ve gerçekleşen işçilik süresi takibi
- Tarih ve/veya araç kilometresiyle çalışan bakım hatırlatmaları
- Geciken ve yaklaşan bakımları önceliklendiren operasyon özeti
- Müşteri adı veya telefonu tutmadan anonim araç koduna bağlı randevu mimarisi
- İş emrine bağlı 22 maddelik dijital araç kabul ve kontrol formu
- Güvenlik, lastik, sıvı, elektrik ve gövde kategorilerinde standart değerlendirme
- İyi, dikkat, kritik ve bekliyor durumlarıyla ölçüm ve bulgu kaydı
- Kontrol kapsamı, dikkat/kritik bulgu sayıları ve 0-100 araç sağlık puanı
- Eksik kontrolü, çözülmemiş kritik bulguyu ve onaysız formu tamamlatmayan kalite kapısı
- Kontrol kilometresini daha yüksekse araç kaydına güvenli biçimde aktarma
- İş emrine bağlı sürümlü parça, işçilik ve diğer maliyet teklifleri
- Süreli, yenilenebilir ve yalnızca hash'i saklanan güvenli müşteri onay bağlantısı
- Müşterinin hesap açmadan anonim araç koduyla teklif onaylama/reddetme ekranı
- Eski bağlantıyı yenilemede otomatik geçersiz kılma ve karar değişikliği koruması
- Yalnızca onaylı teklifi stok yeterliliğini tekrar denetleyerek faturaya dönüştürme
- 7, 30 ve 90 günlük filtrelerle gelir, tahsilat, tamamlanan iş ve işlem süresi analitiği
- Eşit uzunluktaki önceki döneme göre yüzdesel performans karşılaştırmaları
- Teklif onay ve randevuya gelmeme oranlarında açık pay/payda ve eksik veri yönetimi
- Günlük finans ve tamamlanma grafikleri, iş emri/teklif dağılımı ve servis türü analizi
- Kritik stok, geciken bakım, açık kontrol bulgusu ve aktif iş yükü için anlık operasyon kartları
- Masaüstü ve mobil ekranlara uyumlu React arayüzü

## Başlangıç kapsamı

**Ekip ve yetkiler** ekranında işletme sahibi, çalışanın giriş yapacağı e-posta adresine tek kullanımlık davet oluşturur. Çalışan hesabını açıp davet bağlantısını kabul eder. Usta iş emrinin teknik alanlarını, kontrol formunu ve fotoğraf yüklemeyi yönetir. Danışman araç, randevu, atama, teklif ve faturalandırmayı yönetir ve seçilen fotoğrafları müşteriye açabilir. İşletme sahibi ekip rolleri, tahsilat ve iade işlemlerini yönetir. Mevcut hesaplar ekip daveti kabul edilene kadar kendi verilerinin sahibidir. Geliştirme kipi ortak giriş kodunu kullanır. Gerçek atölye verisiyle kullanımda `LOCAL_AUTH_ENABLED=false`, gerçek e-posta teslimi ve HTTPS yapılandırın.

**İş Emirleri → Önce ve sonra fotoğrafları** bölümünde JPEG, PNG veya WebP yükleyebilirsiniz (fotoğraf başına 8 MB, iş emri başına 12 fotoğraf). Fotoğraf özel başlar ve yüklemede dosya metaverileri kaldırılır. Fotoğraflar varsayılan olarak PostgreSQL'de saklanır. Danışman veya işletme sahibi bir fotoğrafı paylaştığında geçerli müşteri teklif bağlantısı üzerinden görüntülenir.

İş Emirleri ekranındaki **Usta incelemesi** bölümünde asistanın ilk taslağı ile güncel kaydı karşılaştırabilir, düzeltmeleri onaylayabilir ve önceki onayları açabilirsiniz. Elle oluşturulan iş emirlerinde ilk düzeltmeden önceki alanlar başlangıç olarak saklanır. **Usta düzeltmelerini CSV indir** düğmesi, hesabınıza ait onayları alan bazında dışa aktarır. İş emrindeki OBD-II koduna tıklayarak aynı aracın o kodla eşleşen iş emirlerini, teşhis ve onarım sonuçlarıyla görebilirsiniz.

- Araç kaydı
- Servis iş emri kaydı
- OBD-II kodu kaydı
- Metinden örnek yapılandırılmış kayıt çıkarma
- Geçmiş vaka arama
- PostgreSQL + pgvector veri altyapısı
- FastAPI API ve React/Vite arayüzü
- Alembic veritabanı migration'ları
- Docker Compose ile tek komut kurulum

LLM tabanlı şema çıkarımı, deney/evaluasyon ekranı ve kanıta dayalı RAG sonraki iterasyonlarda mevcut servis arayüzlerinin arkasına eklenecektir. Arayüzdeki kural motoru ve benzerlik araması kesin teşhis üretmez; kayıt usta tarafından doğrulanmalıdır.

## Çalıştırma

1. `.env.example` dosyasını `.env` adıyla kopyalayın.
2. Proje kökünde çalıştırın:

```bash
docker compose up --build
```

Windows için aynı işlemi yapan yardımcı komut:

```powershell
.\scripts\dev.ps1
```

3. Arayüz: http://localhost:5174
4. API dokümantasyonu: http://localhost:8000/docs
5. Sağlık kontrolü: http://localhost:8000/api/health
6. Geliştirme e-posta kutusu (Mailpit): http://localhost:8026

Uygulama menüsü on üç bölümden oluşur: **Gösterge paneli**, **Araçlar**, **İş emirleri**, **Randevu & bakım**, **Usta & kapasite**, **Analitik**, **Araç kontrolü**, **Teklifler**, **Stok**, **Finans**, **Akıllı asistan**, **AI deneyleri** ve **Hesap ayarları**.

### Usta ve kapasite yönetimi

**Usta & kapasite** ekranında her ekip üyesi ad, uzmanlık, telefon, takvim rengi ve haftalık çalışma kapasitesiyle kaydedilir. Aynı hesap içinde normalize edilmiş usta adı tekrar kullanılamaz. Pasife alınan bir usta geçmiş kayıtlarda kalır ancak yeni randevuya veya iş emrine atanamaz.

Sistem, önümüzdeki yedi güne giren aktif randevuların sürelerini hesaplayıp haftalık kapasiteye böler. Doluluk yüzdesi ile aktif iş emri sayısı birlikte kullanılarak usta **uygun**, **yoğun** veya **aşırı yüklü** olarak sınıflandırılır. Ekran ayrıca atanmamış aktif işleri gösterir; böylece yalnızca takvim çakışması değil, kapasite dağılımı da görülebilir.

İş emrinde sorumlu usta ile tahmini ve gerçekleşen işçilik saatleri saklanır. Bu alanlar ileride usta verimliliği, tahmin doğruluğu ve işçilik maliyeti analizleri için ölçülebilir veri oluşturur.

### Operasyon ve performans analitiği

**Analitik** ekranı 7, 30 veya 90 günlük dönem için faturalandırılan ve tahsil edilen tutarı, tamamlanan iş emri sayısını, ortalama tamamlanma süresini, teklif onay oranını ve randevuya gelmeme oranını hesaplar. Karşılaştırma dönemi mevcut dönemle aynı süre uzunluğuna sahiptir; böylece henüz tamamlanmamış bugün, tam bir önceki günle yanıltıcı biçimde karşılaştırılmaz.

Teklif onay oranı onaylanan veya faturaya dönüşen teklifleri tüm yanıtlanan tekliflere; gelmeme oranı ise gelmedi sonucunu yalnızca tamamlandı/gelmedi sonucu kesinleşmiş randevulara böler. Payda yoksa sistem bunu yüzde sıfır olarak göstermez; “yeterli veri yok” durumunu korur. Finans ve akış grafikleri dönem filtresini izlerken kritik stok, geciken bakım ve açık bulgu kartları mevcut anı gösterir ve bu ayrım ekranda açıkça belirtilir. Tamamlanma zamanı v1.4 ile kaydedilmeye başlandığından, daha eski tamamlanmış iş emirlerine varsayımsal tarih atanmaz; bu kayıtlar genel durum dağılımında kalır ancak dönemsel tamamlanma metriğine girmez.

### Teklif ve müşteri onayı

**Teklifler** ekranında bir iş emrine parça, işçilik ve diğer maliyet kalemleri eklenir. Ara toplam, indirim, KDV ve genel toplam fatura modülüyle aynı sunucu taraflı para hesaplama kurallarını kullanır. Aynı iş emri için yeni sürümler oluşturulabilir; sürüm numarası ve teklif geçerlilik tarihi kaydedilir. Teklif aşamasında stok düşülmez.

Onaya gönderme işlemi rastgele ve tahmin edilmesi güç bir bağlantı anahtarı üretir. Anahtarın kendisi veritabanına yazılmaz; yalnızca SHA-256 özeti saklanır ve bağlantı yalnızca üretildiği anda servis ekranında gösterilir. Bağlantı yenilenirse önceki bağlantı geçersiz hale gelir. `FRONTEND_PUBLIC_URL` değeri müşteri bağlantısının temel adresini belirler.

Müşteri hesap açmadan bağlantıyı açabilir; yalnızca anonim araç kodu, araç açıklaması, bildirilen servis ihtiyacı ve teklif kalemlerini görür. İsim, telefon, açık plaka veya kart bilgisi gösterilmez ve istenmez. Müşteri teklifi onaylayabilir veya reddedebilir ve isteğe bağlı not bırakabilir. Daha önce verilen karar farklı bir kararla değiştirilemez.

Yeni tekliflerde servis yüzde, sabit tutar veya tam peşin ödeme seçer. Müşteri onayından sonra kapora, en fazla 24 saat ve teklifin geçerlilik süresi içinde test bankasıyla ödenebilir. Servis sahibi, teslim aldığı nakit kaporayı açıklamaya ekleyerek kaydedebilir.

Ödeme şartı karşılanınca onarıma geçilebilir ve teklif faturaya dönüştürülebilir. Dönüşüm stok yeterliliğini kontrol eder, kaporayı faturaya bağlar ve kalan bakiyeyi hesaplar. Onarım tamamlandığında müşteri aynı bağlantıdan kalan bakiyeyi test bankasıyla ödeyebilir. İş Emri ekranı teslimi kaydetmeden önce faturanın bakiyesini kontrol eder.

Kapora ödendikten sonra servis, ek parça veya işçilik için ayrı bir talep oluşturur. Müşteri mevcut teklif bağlantısından karar verir. Yalnızca onaylanan kalem toplamı artırır. Önceden kesilen servis faturasında ek parça stoğu, müşteri onayı başarılı olduğunda düşer. Kararı bekleyen talep servisten geri çekilebilir.

Servis, teslimden önce ve tek tahsilat test kartı kaporasıysa işi iptal edip tam kapora iadesi kaydedebilir. Referans numarası teklif ve varsa fatura geçmişinde görünür. Kullanılmayan parçaların stoğa dönmesi için iade formundaki seçenek açıkça seçilir. Bu işlem yerel ödeme simülasyonuna aittir.

### Dijital araç kontrolü ve kalite kapısı

Her iş emri için tek bir dijital araç kontrol formu açılabilir. Form; fren ve güvenlik, lastikler, sıvılar ve kaçaklar, elektrik ve aydınlatma, gövde ve görsel kontrol olmak üzere beş kategoride 22 standart madde içerir. Her madde **iyi**, **dikkat**, **kritik** veya **bekliyor** olarak işaretlenebilir; ölçüm değeri ve bulgu notu ayrıca saklanır.

Araç sağlık puanı yalnızca gerçekten kontrol edilmiş maddeler üzerinden sunucuda hesaplanır: iyi durum 100, dikkat durumu 55, kritik durum 0 puan ağırlığı taşır. Bu puan kesin teknik teşhis değildir; atölyenin standart kabul kontrolünü tutarlı ve ölçülebilir hale getiren bir kalite göstergesidir.

Formun tamamlanması için bütün maddelerin değerlendirilmesi, kritik bulguların giderildi veya usta tarafından ele alındı olarak işaretlenmesi ve usta onayı gerekir. Aynı doğrulamalar arayüzden bağımsız olarak API katmanında da uygulanır. Kontrol sırasında girilen kilometre aracın mevcut kilometresinden yüksekse araç kaydı güncellenir. Form oluşturma, taslak kaydetme ve tamamlama hareketleri sağlık puanı ve kritik bulgu sayısıyla birlikte denetim kaydına yazılır.

### Randevu ve bakım planı

**Randevu & bakım** ekranı haftayı pazartesiden pazara sütunlar halinde gösterir. Her randevu anonim araç kodu, servis türü, başlangıç/bitiş zamanı ve isteğe bağlı usta kaydıyla ilişkilendirilerek kaydedilir. Planlanan, onaylanan, araç geldi, serviste, tamamlandı, iptal ve gelmedi durumları takvim üzerinden değiştirilebilir.

Aynı usta kimliğine birbiriyle kesişen iki aktif zaman aralığı girilirse API ikinci randevuyu reddeder. Tamamlanan, iptal edilen veya gelmedi durumundaki randevular kapasiteyi bloke etmez. Bu kontrol yalnızca arayüzde değil veritabanına yazmadan önce sunucuda yapılır.

Bakım hatırlatmaları bir hedef tarih, hedef kilometre veya ikisi birlikte kullanılarak oluşturulur. Sistem aracın kayıtlı güncel kilometresini hedefle karşılaştırır; hedefe 500 km veya 7 gün kaldığında “yaklaşıyor”, hedef geçildiğinde “gecikti” durumunu üretir. Randevu ve hatırlatma değişiklikleri hesap bazında izole edilir ve denetim geçmişine yazılır. Gizlilik yaklaşımı gereği bu modülde müşteri adı, telefon veya açık plaka tutulmaz.

### AI deney ve değerlendirme laboratuvarı

Önce tamamlanmış iş emri usta onaylı vaka olarak işaretlenir. **AI deneyleri** ekranında bu vaka beklenen doğru cevap seçilir ve aynı arızayı anlatan bağımsız bir müşteri sorgusu yazılır. Beklenen vakanın kayıt metnini doğrudan sorguya kopyalamak veri sızıntısı oluşturacağı için arayüz bunu özellikle uyarır.

Deney çalıştırıldığında aynı veri seti anahtar kelime, semantik ve hibrit aramayla değerlendirilir:

- **Hit@K:** Beklenen doğru vakanın ilk K sonuç içinde bulunma oranı.
- **MRR:** Doğru vakanın sonuç listesindeki sırasını ödüllendiren ortalama ters sıra değeri.
- **Ortalama gecikme:** Bir sorgunun sonuçlanma süresi.

Sonuçlar yöntem ve sorgu bazında veritabanında saklanır. Akıllı asistandaki **Kanıtlı öneri oluştur** seçeneği yalnızca usta onaylı vakaları getirir; en güçlü vakanın doğrulanmış arıza, işlem ve sonuç bilgisini kaynak olarak gösterir. Güven düzeyi vaka sayısı ve benzerlik puanına göre hesaplanır. Çıktı kesin teşhis değildir ve fiziksel kontrol gerektirir.

### Stok ve parça yönetimi

Her parça hesap içinde benzersiz bir stok koduna sahiptir. Başlangıç miktarı, alış/satış fiyatı, ölçü birimi ve kritik stok sınırı kaydedilir. Manuel stok giriş ve çıkışları hareket geçmişinde izlenir; stok eksiye düşürülemez. Faturada stok kartına bağlı bir parça kullanıldığında gerekli miktar eşzamanlı işlemlere karşı kilitlenerek kontrol edilir, fatura ile stok hareketi aynı veritabanı işlemi içinde kaydedilir. Fatura oluşmazsa stok değişikliği de geri alınır.

### Fatura ve ödeme takibi

Finans ekranında bir iş emri için parça, işçilik ve diğer maliyet kalemleri eklenir. Ara toplam, indirim, KDV ve genel toplam sunucuda yeniden hesaplanır. Bir faturaya birden fazla kısmi ödeme girilebilir; bakiye sıfıra ulaştığında fatura otomatik olarak ödendi durumuna geçer. Kalan bakiyeyi aşan ödeme kabul edilmez.

`Kart / harici POS` yöntemi gerçek kart çekimi yapmaz; yalnızca ayrı bir POS cihazında alınmış ödemenin muhasebe kaydını tutar. `3D Secure test kartıyla öde` seçeneği ise eğitim amaçlı kart formunu ve yerel test bankası ekranını açar.

### Test kartı ve 3D Secure simülasyonu

- Test kartı: `4242 4242 4242 4242`
- Son kullanma tarihi: `12/30`
- CVV: `123`
- Başarılı 3D Secure kodu: `123456`
- Diğer 6 haneli kodlar: hatalı
- İşlem süresi: varsayılan 5 dakika
- Hatalı kod sınırı: varsayılan 3 deneme

Kart numarası, son kullanma tarihi ve CVV yalnızca React sayfasının geçici belleğinde doğrulanır; API'ye yalnızca tutar ve test kartının son dört hanesi gönderilir. 3D bağlantı anahtarının kendisi yerine SHA-256 hash'i veritabanında saklanır. Başarılı doğrulama ödemeyi faturaya yalnızca bir kez ekler; tekrar gönderilen aynı başarılı istek çift tahsilat oluşturmaz.

Bu özellik gerçek banka/ödeme kuruluşu entegrasyonu değildir. Üretimde gerçek kart alanları uygulamanın kendi backend'inden geçirilmemeli; PCI uyumlu bir ödeme sağlayıcısının barındırdığı form veya tokenizasyon çözümü kullanılmalıdır. Finans kayıtları resmi e-Fatura/e-Arşiv yerine geçmez.

### Kayıt ve yerel kodla giriş

Yeni kullanıcı önce kayıt ekranında profil ve iletişim bilgilerini girer. Telefon numarası ülke kodundan ayrı tutulur ve yalnızca 6-15 rakam kabul eder. Gizlilik aydınlatması ile kullanım şartları onaylanmadan kayıt tamamlanmaz.

- Geliştirme giriş kodu: `111111`
- Kod yalnızca daha önce kayıt olmuş bir e-posta adresiyle kullanılabilir.
- Başarılı girişte rastgele oturum anahtarı `HttpOnly` çerezle taşınır; veritabanında yalnızca anahtarın hash'i saklanır.
- `LOCAL_AUTH_ENABLED=true` ve sabit kod yalnızca yerel geliştirme içindir. Gerçek ortamda kapatılmalıdır.
- Gerçek ortamda `AUTH_SECRET` uzun ve rastgele bir değere, `AUTH_COOKIE_SECURE=true` olarak ayarlanmalı; `SMTP_*` değerleri gerçek e-posta sağlayıcısıyla değiştirilmelidir.

Mailpit servisi ileride gerçek e-posta OTP akışı yeniden etkinleştirildiğinde test posta kutusu olarak kullanılmak üzere yapılandırmada korunur. Yerel `111111` akışında e-posta gönderilmez.

### Hesap bazlı veri yönetimi

Her yeni araç `owner_id` ile oturum açmış hesaba bağlanır. Araç listeleri, iş emirleri, dashboard istatistikleri ve benzer vaka araması sunucu tarafında bu sahiplik bilgisine göre filtrelenir. Aynı anonim araç kodu farklı servis hesaplarında kullanılabilir; aynı hesap içinde tekrar kullanılamaz.

Hesap, giriş, profil, araç ve iş emri işlemleri `audit_events` tablosuna kaydedilir. Denetim geçmişinin son kayıtları **Hesap ayarları** ekranında görülebilir. Gizli giriş kodu veya oturum anahtarı denetim verisine yazılmaz.

### Yerel yapay zekâ modelleri

- Ses modeli: `faster-whisper/small`, CPU üzerinde INT8
- Embedding modeli: `intfloat/multilingual-e5-small`, 384 boyut
- Vektör veritabanı: PostgreSQL + pgvector, cosine HNSW indeksi

Modeller ilk kullanımda `model_cache` Docker volume'üne indirilir ve sonraki açılışlarda yeniden indirilmez. İlk model indirmesi internet hızına göre birkaç dakika sürebilir. Mevcut iş emirlerinin embedding alanını yeniden üretmek için:

```powershell
docker compose exec -T backend python -m app.backfill_embeddings
```

Embedding modeli geçici olarak yüklenemezse uygulama bunu anlamsal model olarak göstermeden deterministik bir metin-vektörü yedeğine düşer.

PostgreSQL, bilgisayardaki mevcut servislerle çakışmaması için dışarıya `localhost:55432` üzerinden açılır. Docker içindeki servisler kendi aralarında standart 5432 portunu kullanır. Arayüz de aynı nedenle 5174 portundadır.
Bu projeye ait Mailpit arayüzü, bilgisayardaki diğer geliştirme servisleriyle çakışmaması için 8026 portundadır.

## Durdurma

```bash
docker compose down
```

Veritabanını da sıfırlamak için yalnızca gerçekten gerektiğinde:

```bash
docker compose down -v
```

Bu komut geliştirme veritabanındaki tüm kayıtları siler.

## VS Code

Klasörü VS Code ile açın:

```bash
code .
```

Önerilen eklentiler `.vscode/extensions.json` içinde listelenmiştir.

## Kontroller

Çalışan Docker servisleri üzerinde backend testleri, frontend lint ve production build kontrolü:

```powershell
.\scripts\check.ps1
```

Komut; backend testlerini, frontend lint kontrolünü, TypeScript production derlemesini ve canlı API sağlık kontrolünü birlikte çalıştırır.

## Mimari

```text
React/Vite arayüzü
        |  HttpOnly oturum çerezi
        v
FastAPI REST API ----> Mailpit / SMTP
        |
        v
PostgreSQL + pgvector (kullanıcı, OTP hash'i, oturum hash'i ve servis verisi)
```

## Gizlilik

Araştırma verisinde müşteri adı, telefon ve açık plaka saklanmamalıdır. Araçlar anonim kodlarla temsil edilmelidir. Ses kaydı için açık rıza alınmalıdır. Uygulama ham sesi varsayılan olarak transkripsiyondan hemen sonra siler ve yalnızca kullanıcı tarafından doğrulanacak metni arayüze döndürür.

