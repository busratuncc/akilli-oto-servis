type PanelMessage = { kind: "download"; url: string } | { kind: "logout" }
  | { kind: "appointment-intake"; appointmentId: string } | { kind: "vehicle-handover"; orderId: string };

function panelWindow() {
  return window as Window & {
    ReactNativeWebView?: { postMessage: (data: string) => void };
    autoservisNativeHandover?: boolean;
  };
}

function panelBridge() {
  return panelWindow().ReactNativeWebView;
}

export function hasMobilePanel(): boolean {
  return Boolean(panelBridge());
}

export function sendToMobilePanel(message: PanelMessage): boolean {
  const bridge = panelBridge();
  if (!bridge || (message.kind === "vehicle-handover" && !panelWindow().autoservisNativeHandover)) return false;
  bridge.postMessage(JSON.stringify(message));
  return true;
}
