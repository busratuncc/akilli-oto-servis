import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ActivityIndicator, StyleSheet } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { AppearanceProvider, useAppearance } from "../appearance";
import { appointmentIntakeMessages, intakeDraftMessages } from "../intakeDraftMessages";
import { SessionProvider, useSession } from "../session";
import { Button, Center, Notice } from "../ui";

function AppStack() {
  const { account, loading, restoreError, retryRestore } = useSession();
  const { color, theme, language, t } = useAppearance();
  if (loading || restoreError) {
    return (
      <SafeAreaView style={[styles.safe, { backgroundColor: color.background }]}>
        <Center>
          {loading ? <ActivityIndicator color={color.accent} size="large" accessibilityLabel="Oturum kontrol ediliyor" /> :
            <><Notice message={restoreError} /><Button label="Tekrar dene" onPress={retryRestore} /></>}
        </Center>
      </SafeAreaView>
    );
  }
  return (
    <SafeAreaView edges={["top", "bottom"]} style={[styles.safe, { backgroundColor: color.background }]}>
      <StatusBar style={theme === "dark" ? "light" : "dark"} />
      <Stack screenOptions={{
        headerStyle: { backgroundColor: color.toolbar },
        headerTintColor: color.text,
        headerShadowVisible: false,
        contentStyle: { backgroundColor: color.background },
      }}>
        <Stack.Protected guard={!account}>
          <Stack.Screen name="index" options={{ headerShown: false }} />
        </Stack.Protected>
        <Stack.Protected guard={Boolean(account)}>
          <Stack.Screen name="workshop" options={{ headerShown: false }} />
          <Stack.Screen name="new-vehicle" options={{ title: t("vehicles.add") }} />
          <Stack.Screen name="new-order" options={{ title: t("orders.new") }} />
          <Stack.Screen name="intake-drafts" options={{ title: intakeDraftMessages[language].title }} />
          <Stack.Screen name="appointment-intake" options={{ title: appointmentIntakeMessages[language].title }} />
          <Stack.Screen name="orders/[id]" options={{ title: t("orders.title") }} />
          <Stack.Screen name="vehicle-handover" options={{ title: t("handover.title") }} />
          <Stack.Screen name="estimate-payment" options={({ route }) => ({
            title: t((route.params as { action?: string } | undefined)?.action === "refund" ? "extra.cancelRefund" : "estimate.recordDeposit"),
          })} />
          <Stack.Screen name="estimates" options={{ title: t("estimate.title") }} />
          <Stack.Screen name="vehicles/[id]" options={{ title: t("vehicleHistory.title") }} />
          <Stack.Screen name="panel" options={{ headerShown: false }} />
        </Stack.Protected>
      </Stack>
    </SafeAreaView>
  );
}

export default function Layout() {
  return (
    <SessionProvider>
      <AppearanceProvider><AppStack /></AppearanceProvider>
    </SessionProvider>
  );
}

const styles = StyleSheet.create({ safe: { flex: 1 } });
