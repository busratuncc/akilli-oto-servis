module.exports = ({ config }) => {
  if (process.env.EXPO_PUBLIC_LOCAL_PREVIEW !== "1") return config;

  return {
    ...config,
    name: `${config.name} (Yerel)`,
    scheme: "akilliotoservis-local",
    android: { ...config.android, package: `${config.android.package}.local` },
    plugins: [...config.plugins, "./plugins/withLocalAndroidNetwork"],
  };
};
