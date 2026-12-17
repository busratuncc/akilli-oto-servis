# Akıllı Oto Servis Google Play hazırlığı

## Yayın sunucusu

1. Linux sunucuda Docker Engine ve Compose eklentisini kurun. Uygulamanın HTTPS alan adını sunucunun IP adresine yönlendirin. Güvenlik duvarında web için 80 ve 443 numaralı bağlantı noktalarına izin verin.
2. `.env.production.example` dosyasını `.env.production` olarak kopyalayın. URL ve alan adının eşleştiğinden emin olun. Veritabanı parolası ve uygulama gizli anahtarı için ayrı değerler üretin. Her biri için `openssl rand -hex 32` çalıştırabilirsiniz. Dosyayı yalnızca sunucudaki yetkili kullanıcı okuyabilmelidir.
3. E-posta sağlayıcısında gönderen alan adını doğrulayın. SMTP bilgileri yanında erişilebilir bir destek posta kutusu ve veri sorumlusunun adını tanımlayın. Uygulama destek adresini ve veri sorumlusunu gizlilik sayfasında gösterir.
4. `docker compose -f docker-compose.prod.yml --env-file .env.production up --build -d --wait` çalıştırın. `/api/health`, `/privacy` ve `/account-deletion` sayfalarını alan adından açın. SMTP üzerinden bir e-posta kodu alın ve farklı bir ağdan oturum açın.
5. `docker compose -f docker-compose.prod.yml --env-file .env.production exec -T db pg_dump -U autoservis -Fc autoservis > autoservis.dump` komutunu Linux'ta çalıştırarak doğrulanabilir veritabanı yedeği alın. Yedeği sunucu dışında erişimi kısıtlı bir konumda saklayın. Düzenli yedeklemeyi planlayın ve ayrı bir test veritabanına geri yüklemeyi deneyin. İlk yayında temiz veritabanı oluşturulur.
6. Gizlilik politikası metnini kullanılan hizmetlere ve veri saklama sürelerine göre gözden geçirin. Hesap silme e-posta taleplerini izleyecek kişiyi ve doğrulanmış taleplerin nasıl yürütüleceğini belirleyin. Uygulama, e-posta üzerinden talep alır. Hesap ve verilerin silinmesi destek işlemi gerektirir.

Sunucuyu kullandırmadan önce örnek bir iş emri oluşturun ve kısa bir servis sesini metne çevirin. Vaka arama ve Whisper modelleri ilk çalıştırmada indirilir. İlk istek bu nedenle daha uzun sürer. Model dosyaları yeniden başlatmalar arasında Docker biriminde saklanır.

Canlı ortam gerçek e-posta doğrulaması, güvenli oturum çerezi ve yerel deneme kartı kapalı olacak şekilde çalışır. Veritabanı ile FastAPI, Docker ağı üzerinden erişilir. Caddy HTTPS bağlantısını yönetir ve `/api` isteklerini FastAPI'ye iletir.

## Android paketi

1. `cd android` ile Android araçlarının bulunduğu dizine girin. `npm ci` ve ardından `npm run generate -- https://servis.example.com 1 1.0.0` çalıştırın. Örnek adresi uygulamanın gerçek HTTPS adresiyle değiştirin.
2. Android Studio'da üretilen klasörü açın. Windows'ta Gradle proje yolu Türkçe karakter içeriyorsa oluşturma komutuna son parametre olarak `C:/Temp/AkilliOtoServis-Android` gibi yalnızca ASCII karakter içeren bir dizin ekleyin. Android SDK Platform 36 ve Gradle'ın kullandığı Android SDK Build-Tools 35.0.0 kurulu olmalıdır. Telefonda oturum açmayı, mikrofonu, fotoğraf yüklemeyi, PDF indirmeyi ve müşteri bağlantılarını deneyin.
3. Android Studio'da **Build → Generate Signed Bundle / APK → Android App Bundle** yolunu kullanın. Yükleme anahtarını güvenli bir yerde saklayın. İmzalı `.aab` dosyasını Play Console'a yükleyip Play App Signing'i etkinleştirin.
4. Play Console'un **App integrity** bölümünde gösterilen **uygulama imzalama sertifikasının SHA-256 parmak izini** kullanarak aşağıdaki dosyayı `frontend/public/.well-known/assetlinks.json` yoluna yazın. Bu dosyayı ekledikten sonra sunucuda Compose ile web imajını tekrar derleyin. Parmak izini değiştirirseniz tekrar dağıtım yapın.

```json
[
  {
    "relation": ["delegate_permission/common.handle_all_urls"],
    "target": {
      "namespace": "android_app",
      "package_name": "tr.com.akilliotoservis.app",
      "sha256_cert_fingerprints": ["PLAY_APP_SIGNING_SHA256"]
    }
  }
]
```

5. Mağaza metnini, görselleri, uygulama erişimi ve Veri Güvenliği bilgilerini tamamlayın. İnceleme ekibine gerçek atölye verilerine erişemeyen ayrı bir hesap verin. Hesap tasarımında inceleme ekibinin OTP engeline takılmadan giriş yapabilmesini sağlayın. Kişisel geliştirici hesabında kapalı test şartlarını tamamlayın.

### Play inceleme hesabı

İnceleme için kontrol ettiğiniz ayrı bir e-posta adresiyle yeni bir atölye hesabı açın. Hesaba rastgele ve güçlü bir parola verin. Bu atölyeye yalnızca inceleme için hazırlanmış örnek servis verileri girin.

Canlı veritabanında bu hesabın UUID'sini bulun ve sunucu ortam dosyasında `PLAY_REVIEW_ACCOUNT_ID` olarak ayarlayın. Backend ve web imajlarını birlikte güncelleyin. E-posta ve parolayla inceleme hesabının açıldığını, hesabın yalnızca kendi atölyesini gördüğünü ve diğer hesaplara e-posta kodu gönderildiğini doğrulayın. İnceleme hesabının bilgilerini Play Console'daki **Oturum açma bilgileri** formuna girin.

Hesap silme beyanını göndermeden önce `SUPPORT_EMAIL` olarak takip edilen destek posta kutusunu tanımlayın. Canlı `/account-deletion` sayfasını oturum açmadan açıp talep bağlantısının bu adrese yöneldiğini kontrol edin.

Türkçe mağaza açıklaması [PLAY_STORE_LISTING.md](PLAY_STORE_LISTING.md) dosyasındadır.

[Android uygulama imzalama](https://developer.android.com/studio/publish/app-signing) · [Trusted Web Activity alan adı doğrulaması](https://developer.chrome.com/docs/android/trusted-web-activity/quick-start/) · [Play inceleme erişimi](https://support.google.com/googleplay/android-developer/answer/15748846) · [Kapalı test](https://support.google.com/googleplay/android-developer/answer/14151465?hl=en)
