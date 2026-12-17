const { withAppBuildGradle } = require("expo/config-plugins");

module.exports = (config) => {
  if (process.platform !== "win32") return config;

  return withAppBuildGradle(config, (mod) => {
    const stagingDirectory = "android.externalNativeBuild.cmake.buildStagingDirectory = rootProject.file('../.cxx')";
    if (mod.modResults.language === "groovy" && !mod.modResults.contents.includes(stagingDirectory)) {
      mod.modResults.contents += `
${stagingDirectory}
// Keep generated CMake binary directories short enough for Windows Ninja.
tasks.matching { it.name == "generateAutolinkingNewArchitectureFiles" }.configureEach {
    doLast {
        def cmake = layout.buildDirectory.file("generated/autolinking/src/main/jni/Android-autolinking.cmake").get().asFile
        def contents = cmake.getText("UTF-8")
        def directoryIndex = 0
        contents = contents.replaceAll(/(add_subdirectory\\("[^"\\r\\n]+" )[\\w.+-]+\\)/) { match, prefix ->
            return prefix + "rn" + directoryIndex++ + ")"
        }
        cmake.setText(contents, "UTF-8")
    }
}
`;
    }
    return mod;
  });
};
