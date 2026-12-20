type PanelMessage = { kind: "download"; url: string } | { kind: "logout" }
  | { kind: "appointment-intake"; appointmentId: string };

function panelBridge() {
  return (window as Window & { ReactNativeWebView?: { postMessage: (data: string) => void } }).ReactNativeWebView;
}

export function hasMobilePanel(): boolean {
  return Boolean(panelBridge());
}

export function sendToMobilePanel(message: PanelMessage): boolean {
  const bridge = panelBridge();
  if (!bridge) return false;
  bridge.postMessage(JSON.stringify(message));
  return true;
}
