# Akıllı Oto Servis mobil uygulaması

React Native ve Expo ile yazılan Android ekranları `mobile/src/app` altında. Web paneli ve mobil uygulama aynı FastAPI uçlarını kullanıyor. PostgreSQL bağlantısı FastAPI sunucusunda kalıyor.

Randevu, stok, finans ve diğer atölye modülleri uygulama içindeki web panelinde açılır. Bu ekranlar web ile aynı bileşenleri, menü izinlerini ve kayıtları kullanır. Web paneline geçerken uygulama mevcut oturumu sunucu üzerinden aktarır.

## Geliştirme

Node.js 20.19.4 veya üzeri ve Expo SDK 57 ile uyumlu Expo Go kullanın.

```powershell
cd mobile
npm ci
npm start
```

Projeyi Expo Go ile QR kodundan veya Android emülatörüyle `a` tuşuna basarak açın. Kayıtlı servis hesabınızla giriş yapın. Varsayılan API adresi `https://akilliotoservis.com.tr/api`.

Android emülatöründe yerel Docker sunucusunu kullanmak için önce proje kökünde `docker compose up -d` çalıştırın. Ardından `mobile` dizininde şu komutları çalıştırın.

```powershell
$env:EXPO_PUBLIC_API_URL = "http://10.0.2.2:8000/api"
npm start
```

Expo Go’da yerel Android testi için geliştirme araçları kapalı bir önizleme de çalıştırılabilir.

```powershell
$env:EXPO_PUBLIC_LOCAL_PREVIEW = "1"
$env:EXPO_NO_METRO_LAZY = "1"
npx expo start --go --offline --no-dev --minify --port 8096 --max-workers 2
```

Android emülatöründe `adb reverse tcp:8096 tcp:8096` sonrası Expo Go’ya `exp://127.0.0.1:8096` adresini verin. Canlı paketlerde yerel önizleme değişkenini ayarlamayın.

Girişten sonra **İş emirleri → Yeni iş emri** üzerinden araç seçip müşteri şikâyetini kaydedin. **Araçlar** ekranından araç geçmişini açıp ilgili araç için de iş emri oluşturabilirsiniz. İş emri detayında **Önce** veya **Sonra** aşamasını seçip kameradan ya da galeriden fotoğraf ekleyin. Aynı kayıt web panelinde de görünür. Yeni kullanıcılar **Kayıt ol** sekmesinden hesap oluşturabilir.

## Bağımsız Android test APK’sı

Windows’ta Gradle veya CMake uzun ya da Türkçe karakter içeren yollarda hata verirse repo kökünden `mobile` ve `frontend/src` dizinlerini `C:\a` gibi sürücü köküne yakın bir konuma aynı dizin yapısıyla kopyalayın. Kopyadaki `mobile` dizininde `npm ci` çalıştırın. Gradle önbelleği için de kısa ve ASCII karakterli bir yol kullanın. JDK 17 ve Android SDK 36, Build Tools 36.0.0, NDK 27.1.12297006 ile CMake 3.22.1 kurulu olmalı. `ANDROID_HOME` ve `ANDROID_SDK_ROOT` aynı SDK dizinini göstermeli.

```powershell
$env:GRADLE_USER_HOME = "C:\Temp\akilli-gradle"
$env:EXPO_PUBLIC_LOCAL_PREVIEW = "1"
$env:EXPO_PUBLIC_API_URL = "http://127.0.0.1:5174/api"
npx expo prebuild --platform android --no-install
cd android
.\gradlew.bat :app:assembleRelease -PreactNativeArchitectures=x86_64 --max-workers=2
adb reverse tcp:5174 tcp:5174
adb install -r app/build/outputs/apk/release/app-release.apk
```

APK, Expo Go ve Metro olmadan başlar. `x86_64` derlemesi bu mimarideki Android emülatörleri içindir. Test paketi `tr.com.akilliotoservis.app.local` kimliğini kullanır. Docker’daki web paneli ve API, emülatöre yönlendirilen 5174 portundan açılır. Emülatörü yeniden başlattıktan sonra `adb reverse tcp:5174 tcp:5174` komutunu tekrar çalıştırın. Birden çok cihaz bağlıysa ADB komutlarına `-s` ile ilgili cihazın seri numarasını ekleyin. Play sürümünü ayrı bir derlemede, yerel önizleme ayarı kapalıyken ve Play için kullanılan imzayla üretin.

## Google Play paketi

Play Console’a daha önce yüklenen sürümlerden yüksek bir `android.versionCode` seçin. Canlı paket `tr.com.akilliotoservis.app` adıyla `https://akilliotoservis.com.tr/api` adresine bağlanır. Yerel ağ ayarının taşınmaması için Android projesini temiz üreterek başlayın. Telefonlar ve emülatörler için dört Android mimarisini pakete dahil edin. `armeabi-v7a` ve `x86` 32 bit, `arm64-v8a` ve `x86_64` 64 bit sürümlerdir.

```powershell
Remove-Item Env:EXPO_PUBLIC_LOCAL_PREVIEW -ErrorAction SilentlyContinue
Remove-Item Env:EXPO_PUBLIC_API_URL -ErrorAction SilentlyContinue
npx expo prebuild --clean --platform android --no-install
cd android
.\gradlew.bat :app:bundleRelease "-PreactNativeArchitectures=armeabi-v7a,arm64-v8a,x86,x86_64" --max-workers=2
jarsigner -keystore "C:\Yol\mevcut-play-yukleme-anahtari.p12" -signedjar "Akilli-Oto-Servis-Play.aab" "app/build/outputs/bundle/release/app-release.aab" "anahtar-takma-adi"
jarsigner -verify "Akilli-Oto-Servis-Play.aab"
```

İmzayı önceki AAB’nin yükleme sertifikasıyla karşılaştırın. Yeni parola sıfırlama API’sinin ve veritabanı geçişinin canlı ortamda çalıştığını doğruladıktan sonra paketi kapalı test kanalına yükleyin.

```powershell
npm run lint
npm run typecheck
npx expo export --platform android
```
