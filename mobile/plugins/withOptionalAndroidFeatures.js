const { AndroidConfig, withAndroidManifest } = require("expo/config-plugins");

const optionalFeatures = [
  "android.hardware.camera",
  "android.hardware.camera.autofocus",
  "android.hardware.screen.portrait",
];

module.exports = (config) => withAndroidManifest(config, (mod) => {
  const androidManifest = mod.modResults;
  const { manifest } = androidManifest;
  const features = manifest["uses-feature"] ?? [];

  manifest["uses-feature"] = [
    ...features.filter(({ $ }) => !optionalFeatures.includes($["android:name"])),
    ...optionalFeatures.map((name) => ({ $: { "android:name": name, "android:required": "false" } })),
  ];

  // Android follows the device orientation. Expo keeps the iOS portrait setting.
  const activity = AndroidConfig.Manifest.getMainActivityOrThrow(androidManifest);
  delete activity.$["android:screenOrientation"];

  return mod;
});
