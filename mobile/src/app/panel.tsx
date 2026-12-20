import { Directory, File, Paths } from "expo-file-system";
import { randomUUID } from "expo-crypto";
import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import { shareAsync } from "expo-sharing";
import ArrowLeft from "lucide-react-native/icons/arrow-left";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, Alert, BackHandler, Linking, StyleSheet, View } from "react-native";
import { WebView } from "react-native-webview";
import type { WebViewMessageEvent } from "react-native-webview";

import { canOpenPage } from "../../../frontend/src/access";
import { workshopPages } from "../../../frontend/src/navigation";
import { ApiError, api, downloadPanelReport, mobilePanelSource, siteUrl } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { Button, Center, IconButton, Notice } from "../ui";

const exportPath = /^\/api\/(?:inventory\/movements\/export\.(?:csv|pdf)|work-orders\/reviews\/export\.csv|vehicles\/[\da-f-]{36}\/history\/pdf|(?:estimates|invoices)\/[\da-f-]{36}\/pdf)$/i;

function getUrl(value: string) {
  try { return new URL(value, siteUrl); } catch { return null; }
}

export default function WorkshopPanel() {
  const { page } = useLocalSearchParams<{ page: string }>();
  const { account, invalidate, updateUser } = useSession();
  const { color, language, theme, t } = useAppearance();
  const [history, setHistory] = useState(false);
  const [failure, setFailure] = useState(false);
  const [instance, setInstance] = useState(0);
  const webView = useRef<WebView>(null);
  const downloading = useRef(false);
  const refreshAfterHandover = useRef(false);
  const session = account?.session;
  const valid = account && workshopPages.some(({ path }) => path === page) && canOpenPage(account.user.role, page);
  const source = useMemo(() => session && valid ? mobilePanelSource(page, session) : null, [session, page, valid]);
  const preparePage = useMemo(() => `
    window.autoservisNativeHandover = true;
    if (localStorage.getItem("autoservis-theme") === null) localStorage.setItem("autoservis-theme", ${JSON.stringify(theme)});
    if (localStorage.getItem("autoservis-language") === null) localStorage.setItem("autoservis-language", ${JSON.stringify(language)});
    true;
  `, [language, theme]);

  useFocusEffect(useCallback(() => {
    if (refreshAfterHandover.current) {
      refreshAfterHandover.current = false;
      webView.current?.reload();
    }
  }, []));

  useEffect(() => {
    const listener = BackHandler.addEventListener("hardwareBackPress", () => {
      if (!history || failure) return false;
      webView.current?.goBack();
      return true;
    });
    return () => listener.remove();
  }, [failure, history]);

  function leave() {
    if (session) void api.me(session).then(({ user }) => updateUser(user)).catch(() => {});
    router.back();
  }

  async function saveReport(url: URL) {
    if (!session || downloading.current || url.origin !== siteUrl || !exportPath.test(url.pathname)) return;
    downloading.current = true;
    let folder: Directory | undefined;
    try {
      const { filename, mime, contents } = await downloadPanelReport(url, session);
      const cache = new Directory(Paths.cache, "servis-raporlari");
      cache.create({ idempotent: true, intermediates: true });
      folder = new Directory(cache, randomUUID());
      folder.create();
      const file = new File(folder, filename);
      file.create();
      file.write(contents);
      await shareAsync(file.uri, { mimeType: mime, dialogTitle: filename });
    } catch (error) {
      try { if (folder?.exists) folder.delete(); } catch { /* Cached reports can also be cleared by the system. */ }
      if (error instanceof ApiError && error.status === 401) void invalidate().catch(() => setFailure(true));
      else Alert.alert(t("pdf.error"));
    } finally {
      downloading.current = false;
    }
  }

  function allowNavigation(value: string) {
    const url = getUrl(value);
    if (!url) return false;
    if (url.origin === siteUrl) {
      if (exportPath.test(url.pathname)) {
        void saveReport(url);
        return false;
      }
      return true;
    }
    if (url.protocol === "https:" || url.protocol === "mailto:" || url.protocol === "tel:") {
      void Linking.openURL(url.href).catch(() => {});
    }
    return false;
  }

  function receiveMessage({ nativeEvent }: WebViewMessageEvent) {
    if (getUrl(nativeEvent.url)?.origin !== siteUrl) return;
    let message: { kind?: string; url?: unknown; appointmentId?: unknown; orderId?: unknown } | null;
    try { message = JSON.parse(nativeEvent.data); } catch { return; }
    if (message?.kind === "logout" && session) {
      void api.me(session).catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) return invalidate();
      }).catch(() => setFailure(true));
    }
    if (message?.kind === "download" && typeof message.url === "string") {
      const url = getUrl(message.url);
      if (url) void saveReport(url);
    }
    if (message?.kind === "appointment-intake" && page === "/appointments" && valid
      && typeof message.appointmentId === "string" && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(message.appointmentId)) {
      router.push({ pathname: "/appointment-intake", params: { appointmentId: message.appointmentId } });
    }
    if (message?.kind === "vehicle-handover" && page === "/workshop-queue" && valid
      && typeof message.orderId === "string" && /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(message.orderId)) {
      refreshAfterHandover.current = true;
      router.push({ pathname: "/vehicle-handover", params: { orderId: message.orderId } });
    }
  }

  return <View style={[styles.screen, { backgroundColor: color.background }]}>
    <View style={[styles.toolbar, { borderColor: color.border, backgroundColor: color.toolbar }]}>
      <IconButton icon={ArrowLeft} label={language === "tr" ? "Atölyeye dön" : "Back to workshop"} onPress={leave} plain />
    </View>
    {!source || failure ? <Center>
      <Notice message={t(source ? "common.connectionError" : "team.forbidden")} />
      {source && <Button label={t("common.refresh")} secondary onPress={() => {
        setHistory(false); setFailure(false); setInstance((current) => current + 1);
      }} />}
    </Center> : <WebView
      key={instance}
      ref={webView}
      source={source}
      style={styles.screen}
      javaScriptEnabled
      domStorageEnabled
      cacheEnabled={false}
      thirdPartyCookiesEnabled={false}
      allowFileAccess={false}
      allowFileAccessFromFileURLs={false}
      allowUniversalAccessFromFileURLs={false}
      mixedContentMode="never"
      originWhitelist={["*"]}
      setSupportMultipleWindows
      startInLoadingState
      renderLoading={() => <View style={[styles.loading, { backgroundColor: color.background }]}>
        <ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} />
      </View>}
      injectedJavaScriptBeforeContentLoaded={preparePage}
      onShouldStartLoadWithRequest={({ url }) => allowNavigation(url)}
      onOpenWindow={({ nativeEvent }) => {
        const url = getUrl(nativeEvent.targetUrl);
        if (url?.origin === siteUrl && allowNavigation(url.href) && !url.pathname.startsWith("/api/")) {
          webView.current?.injectJavaScript(`location.assign(${JSON.stringify(url.href)}); true;`);
        } else if (url && url.origin !== siteUrl) allowNavigation(url.href);
      }}
      onNavigationStateChange={({ canGoBack }) => setHistory(canGoBack)}
      onMessage={receiveMessage}
      onError={() => setFailure(true)}
      onHttpError={({ nativeEvent }) => {
        if (getUrl(nativeEvent.url)?.pathname === "/api/auth/mobile-web") {
          if (nativeEvent.statusCode === 401) void invalidate().catch(() => setFailure(true));
          else setFailure(true);
        }
      }}
      onRenderProcessGone={() => setFailure(true)}
      onContentProcessDidTerminate={() => setFailure(true)}
    />}
  </View>;
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  toolbar: { borderBottomWidth: StyleSheet.hairlineWidth, paddingHorizontal: 10 },
  loading: { ...StyleSheet.absoluteFill, alignItems: "center", justifyContent: "center" },
});
