import { Link } from "expo-router";
import ArrowLeft from "lucide-react-native/icons/arrow-left";
import Building2 from "lucide-react-native/icons/building-2";
import ChevronDown from "lucide-react-native/icons/chevron-down";
import Eye from "lucide-react-native/icons/eye";
import EyeOff from "lucide-react-native/icons/eye-off";
import KeyRound from "lucide-react-native/icons/key-round";
import Mail from "lucide-react-native/icons/mail";
import Phone from "lucide-react-native/icons/phone";
import UserPlus from "lucide-react-native/icons/user-plus";
import { useRef, useState } from "react";
import { Keyboard, Pressable, StyleSheet, Text, View } from "react-native";

import { COUNTRY_CODES } from "../../../frontend/src/countryCodes";
import { api, errorText, siteUrl } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { AppearanceControls, Brand, Button, ChoiceField, Copy, Field, IconButton, Kicker, NavyPanel, Notice, Screen, TintIcon } from "../ui";

type Step = "register" | "login" | "code" | "reset" | "reset-code";

function AccountNotices() {
  const { color, t } = useAppearance();
  const [open, setOpen] = useState<Record<string, boolean>>({});
  return <View style={{ gap: 8 }}>
    {["privacy", "terms"].map((name) => <View key={name} style={[styles.noticeBox, { backgroundColor: color.input, borderColor: color.border }]}>
      <Pressable accessibilityRole="button" accessibilityState={{ expanded: Boolean(open[name]) }}
        onPress={() => setOpen((current) => ({ ...current, [name]: !current[name] }))} style={styles.noticeHeader}>
        <ChevronDown size={14} color={color.ghostText} style={{ transform: [{ rotate: open[name] ? "0deg" : "-90deg" }] }} />
        <Text style={[styles.label, { color: color.text }]}>{t(`auth.${name}Title`)}</Text>
      </Pressable>
      {open[name] && <Copy small>{t(`auth.${name}Text`)}</Copy>}
    </View>)}
  </View>;
}

function PasswordField({ label, value, update, busy, registration, onSubmit }: {
  label: string; value: string; update: (value: string) => void; busy: boolean; registration: boolean; onSubmit?: () => void;
}) {
  const { t } = useAppearance();
  const [visible, setVisible] = useState(false);
  return <Field label={label} value={value} onChangeText={update} secureTextEntry={!visible} maxLength={128}
    autoCapitalize="none" autoCorrect={false} autoComplete={registration ? "new-password" : "current-password"} editable={!busy}
    returnKeyType={onSubmit ? "go" : "done"} onSubmitEditing={onSubmit}
    action={<IconButton icon={visible ? EyeOff : Eye} plain label={t(visible ? "auth.hidePassword" : "auth.showPassword")}
      onPress={() => setVisible(!visible)} />} />;
}

export default function SignIn() {
  const { signIn } = useSession();
  const { color, language, t } = useAppearance();
  const [step, setStep] = useState<Step>("register");
  const [email, setEmail] = useState("");
  const [registration, setRegistration] = useState({
    full_name: "", workshop_name: "", email: "", phone_country_code: "+90", phone_number: "",
    privacy_accepted: false, terms_accepted: false, marketing_consent: false,
  });
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [code, setCode] = useState("");
  const [delivery, setDelivery] = useState<Awaited<ReturnType<typeof api.requestOtp>>>();
  const [registered, setRegistered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [resetMessage, setResetMessage] = useState("");
  const [phoneError, setPhoneError] = useState(false);
  const sending = useRef(false);

  const isRegister = step === "register";
  const needsCode = step === "code";
  const isReset = step === "reset" || step === "reset-code";
  const confirmsReset = step === "reset-code";
  const displayedEmail = isRegister ? registration.email : email;
  const emailValid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(displayedEmail.trim());
  const passwordValid = Array.from(password).length >= 8;
  const canSubmit = needsCode ? code.length === 6 : emailValid && (
    step === "reset" || (passwordValid && (!confirmsReset || code.length === 6))
  );

  function selectTab(next: Step) {
    if (busy || step === next) return;
    if (next === "login" && isRegister && !email) setEmail(registration.email);
    setStep(next);
    setPassword("");
    setConfirmation("");
    setCode("");
    setDelivery(undefined);
    setRegistered(false);
    setError("");
    setResetMessage("");
  }

  async function submit() {
    if (sending.current || !canSubmit) return;
    if ((isRegister || confirmsReset) && password !== confirmation) return setError(t("auth.passwordMismatch"));
    if (isRegister) {
      if (!registration.privacy_accepted || !registration.terms_accepted) return setError(t("auth.consentRequired"));
      if (!/^\d{6,15}$/.test(registration.phone_number)) return setPhoneError(true);
    }
    sending.current = true;
    Keyboard.dismiss();
    setBusy(true);
    setError("");
    try {
      if (needsCode) {
        await signIn(await api.verifyOtp(email, password, code, language));
        return;
      }
      const nextEmail = displayedEmail.trim();
      if (step === "reset") {
        const result = await api.requestPasswordReset(nextEmail, language);
        setEmail(nextEmail);
        setResetMessage(result.message);
        setStep("reset-code");
        return;
      }
      if (confirmsReset) {
        await api.confirmPasswordReset(nextEmail, password, code, language);
        setPassword("");
        setConfirmation("");
        setCode("");
        setStep("login");
        setResetMessage(t("auth.resetDone"));
        return;
      }
      if (isRegister) {
        await api.register({
          ...registration, full_name: registration.full_name.trim(), workshop_name: registration.workshop_name.trim() || null,
          email: nextEmail, password, preferred_language: language, privacy_accepted: true, terms_accepted: true,
        });
      }
      setEmail(nextEmail);
      const result = await api.requestOtp(nextEmail, password, language).catch((requestError) => {
        if (isRegister) setStep("login");
        throw requestError;
      });
      if (result.auth) {
        await signIn(result.auth);
      } else {
        setDelivery(result);
        setRegistered(isRegister);
        setStep("code");
      }
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }

  const label = needsCode ? t("login.code") : t(isRegister ? "login.email" : "auth.emailLookup");
  const title = t(isReset ? "auth.resetTitle" : needsCode ? "auth.enterCode" : isRegister ? "auth.registerTitle" : "auth.signIn");
  const submitLabel = t(step === "reset" ? "auth.resetSend" : confirmsReset ? "auth.resetConfirm" :
    needsCode ? "login.verify" : isRegister ? "auth.register" : "auth.continue");

  return <Screen login>
    <View style={styles.toolbar}><AppearanceControls /></View>
    <View style={[styles.shell, { backgroundColor: color.panel, borderColor: color.border }]}>
      <NavyPanel variant="login">
        <Brand login />
        <View style={{ gap: 9 }}>
          <Kicker>{t("login.kicker")}</Kicker>
          <Text accessibilityRole="header" style={styles.hero}>{t("auth.heroTitle")}</Text>
          <Text style={styles.heroCopy}>{t("auth.heroSubtitle")}</Text>
        </View>
      </NavyPanel>
      <View style={styles.card}>
        <View style={[styles.tabs, { backgroundColor: color.input, borderColor: color.border }]}>
          {(["register", "login"] as const).map((tab) => {
            const active = tab === "register" ? isRegister : !isRegister;
            const Icon = tab === "register" ? UserPlus : KeyRound;
            const ink = active ? color.accentInk : color.muted;
            return <Pressable key={tab} accessibilityRole="tab" accessibilityState={{ selected: active, disabled: busy }}
              disabled={busy} onPress={() => selectTab(tab)} style={[styles.tab, active && { backgroundColor: color.accent }]}>
              <Icon size={16} color={ink} /><Text style={[styles.label, { color: ink }]}>{t(tab === "register" ? "auth.createAccount" : "auth.signIn")}</Text>
            </Pressable>;
          })}
        </View>
        <TintIcon icon={isRegister ? UserPlus : needsCode ? KeyRound : Mail} size={52} tone="auth" />
        <View style={{ gap: 6 }}>
          <Kicker>{t(isRegister ? "auth.registerKicker" : delivery?.localCode ? "auth.localCodeTitle" : "login.kicker")}</Kicker>
          <Text accessibilityRole="header" style={[styles.formTitle, { color: color.text }]}>{title}</Text>
          {!needsCode && <Copy small>{t(step === "reset" ? "auth.resetEmailHelp" : confirmsReset ? "auth.resetCodeHelp" :
            isRegister ? "auth.registerSubtitle" : "auth.loginSubtitle")}</Copy>}
        </View>
        {isRegister && <>
          <Field label={t("auth.fullName")} placeholder={t("auth.fullNamePlaceholder")} autoComplete="name" maxLength={120}
            value={registration.full_name} onChangeText={(full_name) => setRegistration({ ...registration, full_name })} editable={!busy} />
          <Field label={`${t("auth.workshopName")} (${t("auth.optional")})`} placeholder={t("auth.workshopPlaceholder")} icon={Building2}
            autoComplete="organization" maxLength={160} value={registration.workshop_name}
            onChangeText={(workshop_name) => setRegistration({ ...registration, workshop_name })} editable={!busy} />
        </>}
        {needsCode ? <>
          {registered && <Copy small>{t("auth.registered")}</Copy>}
          {delivery?.needsPasswordSetup && <Copy small>{t("auth.passwordSetupNotice")}</Copy>}
          {delivery?.localCode ? <View style={[styles.noticeBox, { backgroundColor: color.authIcon, borderColor: color.border }]}>
            <Copy small>{t("auth.localCodeHelp")}</Copy><Text style={{ color: color.accent, fontWeight: "800" }}>{delivery.localCode}</Text>
          </View> : <Copy small>{t("login.sent", { email })}</Copy>}
          <Field label={label} value={code} placeholder="000000" maxLength={6} keyboardType="number-pad" editable={!busy}
            autoComplete="one-time-code" style={styles.otp} onChangeText={(value) => setCode(value.replace(/\D/g, ""))}
            returnKeyType="go" onSubmitEditing={() => void submit()} />
        </> : !confirmsReset && <Field label={label} placeholder={t("login.emailPlaceholder")} value={displayedEmail} autoComplete="email"
          autoCorrect={false} autoCapitalize="none" keyboardType="email-address" editable={!busy}
          onChangeText={(value) => isRegister ? setRegistration({ ...registration, email: value }) : setEmail(value)} />}
        {isRegister && <View style={{ gap: 5 }}>
          <Text style={[styles.label, { color: color.text }]}>{t("auth.phone")}</Text>
          <View style={{ flexDirection: "row", gap: 8 }}>
            <View style={{ width: 104 }}>
              <ChoiceField label={language === "tr" ? "Ülke kodu" : "Country code"} hiddenLabel disabled={busy}
                value={registration.phone_country_code} choices={COUNTRY_CODES.map(({ code, label: country }) => ({ value: code, label: country }))}
                onChange={(phone_country_code) => setRegistration({ ...registration, phone_country_code })} />
            </View>
            <View style={{ flex: 1 }}>
              <Field hiddenLabel label={t("auth.phone")} placeholder={t("auth.phonePlaceholder")} value={registration.phone_number}
                keyboardType="phone-pad" autoComplete="tel-national" editable={!busy} maxLength={15} icon={Phone}
                onChangeText={(value) => {
                  setPhoneError(/\D/.test(value));
                  setRegistration({ ...registration, phone_number: value.replace(/\D/g, "") });
                }} />
            </View>
          </View>
          {phoneError ? <Notice message={t("auth.phoneDigitsOnly")} /> : <Copy small>{t("auth.phoneHelp")}</Copy>}
        </View>}
        {resetMessage !== "" && <Text accessibilityLiveRegion="polite" style={{ color: color.text }}>{resetMessage}</Text>}
        {confirmsReset && <Field label={t("auth.resetCode")} value={code} placeholder="000000" maxLength={6}
          keyboardType="number-pad" autoComplete="one-time-code" editable={!busy}
          onChangeText={(value) => setCode(value.replace(/\D/g, ""))} />}
        {!needsCode && step !== "reset" && <PasswordField key={step}
          label={t(confirmsReset ? "auth.resetNewPassword" : "auth.password")} value={password} update={setPassword}
          busy={busy} registration={isRegister || confirmsReset} onSubmit={step === "login" ? () => void submit() : undefined} />}
        {(isRegister || confirmsReset) &&
          <PasswordField label={t("auth.confirmPassword")} value={confirmation} update={setConfirmation} busy={busy} registration />}
        {(isRegister || confirmsReset) && <Copy small>{t("auth.passwordHelp")}</Copy>}
        {step === "login" && <>
          <Copy small>{t("auth.existingPasswordHelp")}</Copy>
          <Button label={t("auth.forgotPassword")} secondary disabled={busy} onPress={() => selectTab("reset")} />
        </>}
        {isRegister && <>
          <AccountNotices />
          {([["privacy_accepted", "auth.privacyAccept"], ["terms_accepted", "auth.termsAccept"], ["marketing_consent", "auth.marketingAccept"]] as const)
            .map(([key, message]) => <Pressable key={key} accessibilityRole="checkbox" accessibilityState={{ checked: registration[key] }}
              disabled={busy} onPress={() => setRegistration({ ...registration, [key]: !registration[key] })} style={styles.checkRow}>
              <Text style={[styles.check, { borderColor: registration[key] ? color.accent : color.inputBorder,
                backgroundColor: registration[key] ? color.accent : color.input }]}>{registration[key] ? "✓" : ""}</Text>
              <Text style={[styles.checkLabel, { color: color.text }]}>{t(message)}</Text>
            </Pressable>)}
        </>}
        <Notice message={error} />
        <Button label={submitLabel} busy={busy}
          disabled={!canSubmit || (isRegister && registration.full_name.trim().length < 2)}
          onPress={() => void submit()} />
        {(needsCode || isReset) ? <Button label={t("login.back")} icon={ArrowLeft} secondary disabled={busy} onPress={() => selectTab("login")} /> :
          <Text style={[styles.switch, { color: color.muted }]}>
            {t(isRegister ? "auth.haveAccount" : "auth.noAccount")}{" "}
            <Text accessibilityRole="link" style={{ color: color.accent, fontWeight: "800" }}
              onPress={() => selectTab(isRegister ? "login" : "register")}>{t(isRegister ? "auth.signIn" : "auth.createAccount")}</Text>
          </Text>}
        {!isRegister && <View style={{ paddingTop: 18, borderTopWidth: 1, borderColor: color.border }}><AccountNotices /></View>}
        <View style={styles.links}>
          <Link href={`${siteUrl}/privacy`} style={{ color: color.accent }}>{t("release.privacy")}</Link>
          <Link href={`${siteUrl}/account-deletion`} style={{ color: color.accent }}>{t("release.deletion")}</Link>
        </View>
      </View>
    </View>
  </Screen>;
}

const styles = StyleSheet.create({
  toolbar: { flexDirection: "row", justifyContent: "flex-end", gap: 8 },
  shell: { borderWidth: 1, borderRadius: 26, overflow: "hidden" },
  hero: { color: "#ffffff", fontSize: 32, lineHeight: 35, letterSpacing: -1.6, fontWeight: "800" },
  heroCopy: { color: "#b9c8d5", fontSize: 16, lineHeight: 24 },
  card: { paddingHorizontal: 24, paddingTop: 32, paddingBottom: 38, gap: 14 },
  tabs: { flexDirection: "row", gap: 5, borderWidth: 1, borderRadius: 12, padding: 4, marginBottom: 8 },
  tab: { flex: 1, flexDirection: "row", justifyContent: "center", alignItems: "center", gap: 7, minHeight: 38, borderRadius: 9 },
  label: { fontSize: 13, fontWeight: "800", flexShrink: 1 },
  formTitle: { fontSize: 25, fontWeight: "800", letterSpacing: -0.75 },
  otp: { textAlign: "center", fontSize: 23, letterSpacing: 10, fontWeight: "800", height: 58 },
  noticeBox: { borderWidth: 1, borderRadius: 10, padding: 10, gap: 8 },
  noticeHeader: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: 26 },
  checkRow: { flexDirection: "row", alignItems: "center", gap: 10, minHeight: 31 },
  check: { width: 18, height: 18, borderWidth: 1, borderRadius: 3, color: "#fff", textAlign: "center", lineHeight: 16 },
  checkLabel: { flex: 1, fontSize: 12, fontWeight: "600" },
  switch: { textAlign: "center", fontSize: 12, lineHeight: 19 },
  links: { flexDirection: "row", flexWrap: "wrap", justifyContent: "center", gap: 12, fontSize: 12 },
});
