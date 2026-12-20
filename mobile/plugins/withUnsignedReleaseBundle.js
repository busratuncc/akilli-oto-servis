const { withAppBuildGradle, withAndroidManifest } = require("expo/config-plugins");

module.exports = (config) => {
  if (process.env.EXPO_PUBLIC_LOCAL_PREVIEW === "1") return config;

  config = withAppBuildGradle(config, (mod) => {
    const unsignedRelease = "android.buildTypes.release.signingConfig = null";
    if (mod.modResults.language === "groovy" && !mod.modResults.contents.includes(unsignedRelease)) {
      mod.modResults.contents += `
// Sign the Play bundle separately with the registered upload key.
${unsignedRelease}
// Extract native libraries at install time so SoLoader can find them under ARM translation.
android.packagingOptions.jniLibs.useLegacyPackaging = true
`;
    }
    return mod;
  });

  return withAndroidManifest(config, (mod) => {
    const [application] = mod.modResults.manifest.application;
    if (application.$["android:networkSecurityConfig"] === "@xml/local_preview_network") {
      delete application.$["android:networkSecurityConfig"];
    }
    return mod;
  });
};
