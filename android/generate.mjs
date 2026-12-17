import { readFile, mkdir } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { ConsoleLog, fetchUtils, TwaGenerator, TwaManifest } from "@bubblewrap/core";

const [site, versionCode = "1", appVersion = "1.0.0", output] = process.argv.slice(2);
const url = new URL(site ?? "https://servis.example.com");
if (url.protocol !== "https:" || url.href !== `${url.origin}/` || url.username || url.password) {
  throw new Error("Enter the web application's HTTPS origin, without a path.");
}
if (!/^[1-9]\d*$/.test(versionCode) || Number(versionCode) > 2100000000 || !/^\d+\.\d+\.\d+$/.test(appVersion)) {
  throw new Error("Use a valid Android version code and a version name such as 1.0.0.");
}

const icon = await readFile(new URL("../frontend/public/icons/app-512.png", import.meta.url));
const iconServer = createServer((_request, response) => {
  response.writeHead(200, { "Content-Type": "image/png" });
  response.end(icon);
});
await new Promise((resolve, reject) => {
  iconServer.once("error", reject);
  iconServer.listen(0, "127.0.0.1", resolve);
});

const generated = output ? resolve(output) : fileURLToPath(new URL("./generated/", import.meta.url));
const colors = {
  themeColor: "#142231", themeColorDark: "#142231", navigationColor: "#142231",
  navigationColorDark: "#142231", backgroundColor: "#142231",
};
try {
  fetchUtils.setFetchEngine("node-fetch");
  const iconUrl = `http://127.0.0.1:${iconServer.address().port}/icon.png`;
  const manifest = new TwaManifest({
    packageId: "tr.com.akilliotoservis.app",
    name: "Akıllı Oto Servis",
    launcherName: "Akıllı Servis",
    host: url.host,
    startUrl: "/",
    display: "standalone",
    fallbackType: "customtabs",
    appVersionCode: Number(versionCode),
    appVersion,
    iconUrl,
    maskableIconUrl: iconUrl,
    enableNotifications: false,
    // Android Browser Helper 2.8.0 updates this activity at launch.
    enableSiteSettingsShortcut: true,
    minSdkVersion: 26,
    splashScreenFadeOutDuration: 300,
    ...colors,
  });
  await mkdir(generated, { recursive: true });
  await new TwaGenerator().createTwaProject(generated, manifest, new ConsoleLog());
  console.log(`Android project generated for ${url.origin} in ${generated}`);
} finally {
  await new Promise((resolve) => iconServer.close(resolve));
}
