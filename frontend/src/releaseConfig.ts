export const testCardPaymentsEnabled = import.meta.env.VITE_TEST_CARD_PAYMENTS_ENABLED !== "false";
export const localLoginEnabled = import.meta.env.VITE_LOCAL_LOGIN_ENABLED !== "false";
export const supportEmail = import.meta.env.VITE_SUPPORT_EMAIL?.trim();
export const dataController = import.meta.env.VITE_DATA_CONTROLLER?.trim();
