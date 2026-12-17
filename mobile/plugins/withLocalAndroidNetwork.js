const { withAndroidManifest, withDangerousMod } = require("expo/config-plugins");
const { mkdir, writeFile } = require("node:fs/promises");
const path = require("node:path");

module.exports = (config) => {
  config = withAndroidManifest(config, (mod) => {
    const [application] = mod.modResults.manifest.application;
    application.$["android:networkSecurityConfig"] = "@xml/local_preview_network";
    return mod;
  });

  return withDangerousMod(config, ["android", async (mod) => {
    const resources = path.join(mod.modRequest.platformProjectRoot, "app", "src", "main", "res", "xml");
    await mkdir(resources, { recursive: true });
    await writeFile(path.join(resources, "local_preview_network.xml"), `<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
  <base-config cleartextTrafficPermitted="false" />
  <domain-config cleartextTrafficPermitted="true">
    <domain includeSubdomains="false">10.0.2.2</domain>
    <domain includeSubdomains="false">127.0.0.1</domain>
    <domain includeSubdomains="false">localhost</domain>
  </domain-config>
</network-security-config>
`);
    return mod;
  }]);
};
