const path = require("node:path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);
const sharedFrontend = path.resolve(__dirname, "../frontend/src");
config.watchFolders = [...config.watchFolders, sharedFrontend];

// Shared hooks must use the same React instance as React Native's renderer.
const resolveRequest = config.resolver.resolveRequest;
config.resolver.resolveRequest = (context, moduleName, platform) => {
  const relativeOrigin = path.relative(sharedFrontend, context.originModulePath);
  const isSharedFrontend = relativeOrigin !== ".." && !relativeOrigin.startsWith(`..${path.sep}`) && !path.isAbsolute(relativeOrigin);
  const request = isSharedFrontend && moduleName === "react"
    ? require.resolve("react", { paths: [__dirname] })
    : moduleName;
  return (resolveRequest ?? context.resolveRequest)(context, request, platform);
};

module.exports = config;
