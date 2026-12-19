import { LinearGradient } from "expo-linear-gradient";
import ChevronDown from "lucide-react-native/icons/chevron-down";
import Languages from "lucide-react-native/icons/languages";
import Moon from "lucide-react-native/icons/moon";
import Sun from "lucide-react-native/icons/sun";
import Wrench from "lucide-react-native/icons/wrench";
import type { LucideIcon } from "lucide-react-native";
import type { PropsWithChildren, ReactNode } from "react";
import { useState } from "react";
import { ActivityIndicator, Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import type { TextInputProps, ViewStyle } from "react-native";

import type { WorkOrderStatus } from "../../frontend/src/types";
import { vehicleSearchKey } from "../../frontend/src/utils";
import { useAppearance } from "./appearance";

export function Screen({ children, header, login = false }: PropsWithChildren<{ header?: ReactNode; login?: boolean }>) {
  const { color, theme } = useAppearance();
  return <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
    <ScrollView keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      style={{ backgroundColor: login && theme === "light" ? "#edf1f5" : color.background }}>
      {header}
      <View style={[styles.content, login && styles.loginContent]}>{children}</View>
    </ScrollView>
  </KeyboardAvoidingView>;
}

export function Center({ children }: PropsWithChildren) {
  const { color } = useAppearance();
  return <View style={[styles.center, { backgroundColor: color.background }]}>{children}</View>;
}

export function Card({ children, form, style }: PropsWithChildren<{ form?: boolean; style?: ViewStyle }>) {
  const { color } = useAppearance();
  return <View style={[styles.card, { backgroundColor: color.panel, borderColor: color.border },
    form && { borderTopWidth: 3, borderTopColor: color.accent }, style]}>{children}</View>;
}

export function Kicker({ children }: PropsWithChildren) {
  const { color, language } = useAppearance();
  return <Text style={[styles.kicker, { color: color.accent }]}>
    {typeof children === "string" ? children.toLocaleUpperCase(language === "tr" ? "tr-TR" : "en-GB") : children}
  </Text>;
}

export function Title({ children, small = false }: PropsWithChildren<{ small?: boolean }>) {
  const { color } = useAppearance();
  return <Text accessibilityRole="header" style={[small ? styles.smallTitle : styles.title, { color: color.text }]}>{children}</Text>;
}

export function Heading({ kicker, title, subtitle, children }: PropsWithChildren<{ kicker: string; title: string; subtitle?: string }>) {
  return <View style={styles.heading}>
    <View style={{ gap: 5 }}>
      <Kicker>{kicker}</Kicker><Title>{title}</Title>
      {subtitle && <Copy>{subtitle}</Copy>}
    </View>
    {children}
  </View>;
}

export function Copy({ children, small = false }: PropsWithChildren<{ small?: boolean }>) {
  const { color } = useAppearance();
  return <Text style={[small ? styles.smallCopy : styles.copy, { color: color.muted }]}>{children}</Text>;
}

export function Notice({ message }: { message: string }) {
  const { color } = useAppearance();
  return message ? <Text accessibilityRole="alert" style={[styles.notice, {
    color: color.error, backgroundColor: color.errorBg, borderColor: color.errorBorder,
  }]}>{message}</Text> : null;
}

export function Field({ label, icon: Icon, action, hiddenLabel = false, style, ...props }: TextInputProps & {
  label: string; icon?: LucideIcon; action?: ReactNode; hiddenLabel?: boolean;
}) {
  const { color } = useAppearance();
  return <View style={styles.field}>
    {!hiddenLabel && <Text style={[styles.label, { color: color.text }]}>{label}</Text>}
    <View style={[styles.inputRow, { backgroundColor: color.input, borderColor: color.inputBorder }]}>
      {Icon && <Icon size={17} color="#8994a1" style={{ marginLeft: 11 }} />}
      <TextInput {...props} accessibilityLabel={label} placeholderTextColor={color.muted}
        selectionColor={color.accent} style={[styles.input, { color: color.text }, props.multiline && styles.multiline, style]} />
      {action}
    </View>
  </View>;
}

export function Button({ label, onPress, disabled = false, busy = false, secondary = false, selected, icon: Icon }: {
  label: string; onPress: () => void; disabled?: boolean; busy?: boolean; secondary?: boolean;
  selected?: boolean; icon?: LucideIcon;
}) {
  const { color } = useAppearance();
  const ink = secondary ? (selected ? color.accent : color.ghostText) : color.accentInk;
  return <Pressable accessibilityRole="button" accessibilityLabel={label}
    accessibilityState={{ disabled: disabled || busy, busy, selected }}
    disabled={disabled || busy} onPress={onPress}
    style={({ pressed }) => [styles.button, {
      backgroundColor: secondary ? color.ghost : color.accent,
      borderColor: secondary && !selected ? color.border : color.accent,
    }, (disabled || busy || pressed) && styles.dimmed]}>
    {busy ? <ActivityIndicator color={ink} /> : <>{Icon && <Icon size={17} color={ink} />}
      <Text style={[styles.buttonText, { color: ink }]}>{label}</Text></>}
  </Pressable>;
}

export function IconButton({ icon: Icon, label, onPress, disabled, plain }: {
  icon: LucideIcon; label: string; onPress: () => void; disabled?: boolean; plain?: boolean;
}) {
  const { color } = useAppearance();
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled} onPress={onPress}
    style={({ pressed }) => [styles.iconButton, {
      borderColor: plain ? "transparent" : color.border, backgroundColor: plain ? "transparent" : color.ghost,
    }, (pressed || disabled) && styles.dimmed]}>
    <Icon size={18} color={color.ghostText} />
  </Pressable>;
}

export function AppearanceControls({ changeLanguage }: { changeLanguage?: (language: "tr" | "en") => void }) {
  const { theme, toggleTheme, color, language, setLanguage, t } = useAppearance();
  const select = changeLanguage ?? setLanguage;
  return <>
    <Pressable accessibilityRole="button" accessibilityLabel={t("common.language")}
      onPress={() => Alert.alert(t("common.language"), undefined, [
        { text: "TR", onPress: () => select("tr") }, { text: "EN", onPress: () => select("en") },
        { text: t("common.cancel"), style: "cancel" },
      ])} style={[styles.language, { borderColor: color.border, backgroundColor: color.ghost }]}>
      <Languages size={15} color={color.ghostText} />
      <Text style={[styles.buttonText, { color: color.text, fontSize: 12 }]}>{language.toUpperCase()}</Text>
      <ChevronDown size={11} color={color.ghostText} />
    </Pressable>
    <IconButton icon={theme === "dark" ? Sun : Moon} label={t(theme === "dark" ? "common.light" : "common.dark")} onPress={toggleTheme} />
  </>;
}

export function ChoiceField({ label, value, choices, onChange, disabled, hiddenLabel, searchPlaceholder }: {
  label: string; value: string; choices: readonly { value: string; label: string }[];
  onChange: (value: string) => void; disabled?: boolean; hiddenLabel?: boolean; searchPlaceholder?: string;
}) {
  const { color, t } = useAppearance();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const term = vehicleSearchKey(search);
  const visible = term ? choices.filter((choice) => vehicleSearchKey(choice.label).includes(term)) : choices;
  function close() {
    setOpen(false);
    setSearch("");
  }
  return <View style={styles.field}>
    {!hiddenLabel && <Text style={[styles.label, { color: color.text }]}>{label}</Text>}
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ expanded: open, disabled }}
      disabled={disabled} onPress={() => setOpen(true)} style={[styles.choice, { backgroundColor: color.input, borderColor: color.inputBorder }]}>
      <Text numberOfLines={1} style={{ flex: 1, color: color.text, fontSize: 15 }}>{choices.find((choice) => choice.value === value)?.label ?? label}</Text>
      <ChevronDown size={15} color={color.ghostText} />
    </Pressable>
    <Modal visible={open} transparent animationType="fade" onRequestClose={close}>
      <View style={styles.modal}>
        <Card style={styles.choiceCard}>
          <Title small>{label}</Title>
          {searchPlaceholder && <Field label={searchPlaceholder} placeholder={searchPlaceholder} hiddenLabel
            value={search} onChangeText={setSearch} autoCorrect={false} />}
          <ScrollView showsVerticalScrollIndicator={false} keyboardShouldPersistTaps="handled">
            {visible.map((choice) => <Pressable key={choice.value} accessibilityRole="button"
              accessibilityState={{ selected: choice.value === value }} style={{ paddingVertical: 12, borderBottomWidth: 1, borderColor: color.border }}
                onPress={() => { close(); onChange(choice.value); }}>
              <Text style={{ color: choice.value === value ? color.accent : color.text, fontSize: 15 }}>{choice.label}</Text>
            </Pressable>)}
          </ScrollView>
          {visible.length === 0 && Boolean(term) && <Copy small>{t("vehicles.noMatch")}</Copy>}
          <Button label={t("common.cancel")} onPress={close} secondary />
        </Card>
      </View>
    </Modal>
  </View>;
}

export function Brand({ login = false }: { login?: boolean }) {
  const { t } = useAppearance();
  return <View style={styles.brand}>
    <View style={[styles.mark, login && { width: 46, height: 46 }]}><Wrench size={22} color="#fff" /></View>
    <View style={{ gap: 2 }}>
      <Text style={styles.brandName}>{t("app.name")}</Text>
      {!login && <Text style={styles.brandCopy}>{t("app.workshop")}</Text>}
    </View>
  </View>;
}

export function TintIcon({ icon: Icon, tone = "orange", size = 44 }: {
  icon: LucideIcon; tone?: "orange" | "blue" | "green" | "purple" | "auth"; size?: number;
}) {
  const { color } = useAppearance();
  const tones = { orange: ["#fff1e9", color.accent], blue: ["#edf3ff", "#3468d4"],
    green: ["#eaf8f3", "#168765"], purple: ["#f3efff", "#7857c5"], auth: [color.authIcon, color.accent] };
  const [backgroundColor, ink] = tones[tone];
  return <View style={[styles.tintIcon, { width: size, height: size, backgroundColor }]}>
    <Icon size={size >= 50 ? 25 : size >= 44 ? 21 : 18} color={ink} />
  </View>;
}

const statusColors: Record<WorkOrderStatus, [string, string]> = {
  draft: ["#eef0f2", "#687381"], inspection: ["#eaf1ff", "#295fb9"], repairing: ["#fff0e6", "#b14f19"],
  waiting_parts: ["#fff8dc", "#8a6813"], completed: ["#e8f8f2", "#0b7555"], cancelled: ["#fff0ed", "#a93f35"],
};

export function StatusBadge({ status }: { status: WorkOrderStatus }) {
  const { t } = useAppearance();
  const [backgroundColor, color] = statusColors[status];
  return <Text style={[styles.badge, { backgroundColor, color }]}>{t(`status.${status}`)}</Text>;
}

export function NavyPanel({ children, variant }: PropsWithChildren<{ variant: "welcome" | "login" }>) {
  const login = variant === "login";
  return <LinearGradient colors={login ? ["#111f2e", "#263f57"] : ["#172638", "#263e55"]}
    start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={[styles.navyPanel, login && styles.navyLogin]}>
    <View pointerEvents="none" style={[styles.ring, login && styles.loginRing]} />
    {children}
  </LinearGradient>;
}

const styles = StyleSheet.create({
  content: { width: "100%", maxWidth: 850, alignSelf: "center", paddingHorizontal: 14, paddingTop: 22, paddingBottom: 45, gap: 22 },
  loginContent: { maxWidth: 560, paddingTop: 18, paddingHorizontal: 16, gap: 18 },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 16 },
  card: { borderRadius: 18, borderWidth: 1, padding: 22, gap: 14 },
  heading: { gap: 22 },
  kicker: { fontSize: 11, letterSpacing: 1.1, fontWeight: "800" },
  title: { fontSize: 27, letterSpacing: -0.8, fontWeight: "800" },
  smallTitle: { fontSize: 18, fontWeight: "700" },
  copy: { fontSize: 16, lineHeight: 24 },
  smallCopy: { fontSize: 12, lineHeight: 18 },
  notice: { borderRadius: 10, borderWidth: 1, padding: 11, fontSize: 13, lineHeight: 19 },
  field: { gap: 7, minWidth: 0 },
  label: { fontSize: 13, fontWeight: "700" },
  inputRow: { flexDirection: "row", alignItems: "center", borderWidth: 1, borderRadius: 10, overflow: "hidden" },
  input: { flex: 1, paddingHorizontal: 11, paddingVertical: 9, minHeight: 42, fontSize: 16, minWidth: 0 },
  multiline: { minHeight: 92, textAlignVertical: "top" },
  button: { minHeight: 42, flexDirection: "row", gap: 8, alignItems: "center", justifyContent: "center",
    borderRadius: 11, paddingHorizontal: 12, paddingVertical: 8, borderWidth: 1 },
  dimmed: { opacity: 0.55 },
  buttonText: { fontSize: 14, fontWeight: "700", textAlign: "center", flexShrink: 1 },
  iconButton: { width: 38, minHeight: 38, alignItems: "center", justifyContent: "center", borderRadius: 10, borderWidth: 1 },
  language: { borderRadius: 10, borderWidth: 1, height: 38, paddingHorizontal: 7, flexDirection: "row", alignItems: "center", gap: 4 },
  choice: { flexDirection: "row", alignItems: "center", gap: 8, borderWidth: 1, borderRadius: 10, minHeight: 42, paddingHorizontal: 11 },
  modal: { flex: 1, backgroundColor: "#0009", justifyContent: "center", padding: 22 },
  choiceCard: { maxHeight: "78%", width: "100%", alignSelf: "center", maxWidth: 460 },
  brand: { flexDirection: "row", gap: 12, alignItems: "center" },
  mark: { width: 42, height: 42, borderRadius: 13, alignItems: "center", justifyContent: "center", backgroundColor: "#ee6c2f" },
  brandName: { color: "#fff", fontWeight: "800", fontSize: 16, letterSpacing: -0.16 },
  brandCopy: { color: "#9fb0c0", fontSize: 12 },
  tintIcon: { alignItems: "center", justifyContent: "center", borderRadius: 13 },
  badge: { alignSelf: "flex-start", paddingHorizontal: 8, paddingVertical: 5, borderRadius: 99, fontSize: 11, fontWeight: "800" },
  navyPanel: { overflow: "hidden", padding: 22, borderRadius: 20, gap: 22 },
  navyLogin: { borderRadius: 0, padding: 24, minHeight: 260, gap: 34 },
  ring: { position: "absolute", width: 280, height: 280, borderRadius: 140, borderWidth: 42, borderColor: "#ffffff0b", right: -20, top: -170 },
  loginRing: { width: 402, height: 402, borderRadius: 201, borderWidth: 46, right: -176, top: -146 },
});
