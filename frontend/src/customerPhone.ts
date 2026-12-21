export function normalizeCustomerPhone(value: string): string | null {
  let phone = value.trim().replace(/[ \t().-]/g, "");
  if (phone.startsWith("00")) phone = `+${phone.slice(2)}`;
  else if (/^0?[2-9][0-9]{9}$/.test(phone)) phone = `+90${phone.slice(-10)}`;
  else if (/^90[2-9][0-9]{9}$/.test(phone)) phone = `+${phone}`;

  if (!/^\+[1-9][0-9]{7,14}$/.test(phone) || (phone.startsWith("+90") && !/^\+90[2-9][0-9]{9}$/.test(phone))) return null;
  return phone;
}
