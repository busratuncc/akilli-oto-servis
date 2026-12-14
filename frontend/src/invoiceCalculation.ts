function hundredths(value: string): bigint {
  const scaled = Math.round(Number(value) * 100);
  return Number.isSafeInteger(scaled) && scaled >= 0 ? BigInt(scaled) : 0n;
}

export function invoicePreview(
  lines: { quantity: string; unit_price: string; tax_rate: string }[],
  discount: string,
) {
  // Work in integer hundredths to match the API's Decimal ROUND_HALF_UP.
  const lineCents = lines.map(({ quantity, unit_price }) => (hundredths(quantity) * hundredths(unit_price) + 50n) / 100n);
  const subtotal = lineCents.reduce((sum, amount) => sum + amount, 0n);
  const discountCents = hundredths(discount);
  const appliedDiscount = discountCents > subtotal ? subtotal : discountCents;
  const bases = new Map<bigint, bigint>();
  lines.forEach((line, index) => {
    const rate = hundredths(line.tax_rate);
    bases.set(rate, (bases.get(rate) ?? 0n) + lineCents[index]);
  });
  let remaining = appliedDiscount;
  const groups = Array.from(bases, ([rate, amount]) => {
    const weighted = appliedDiscount * amount;
    const share = subtotal ? weighted / subtotal : 0n;
    remaining -= share;
    return { rate, base: amount - share, remainder: subtotal ? weighted % subtotal : 0n };
  });
  const ranked = [...groups].sort((a, b) => Number(b.remainder - a.remainder) || Number(a.rate - b.rate));
  for (const group of ranked.slice(0, Number(remaining))) group.base -= 1n;
  groups.sort((a, b) => Number(a.rate - b.rate));
  const taxGroups = groups.map(({ rate, base }) => ({ rate, base, tax: (base * rate + 5000n) / 10000n }));
  const tax = taxGroups.reduce((sum, group) => sum + group.tax, 0n);
  return {
    lineTotals: lineCents.map((amount) => Number(amount) / 100),
    subtotal: Number(subtotal) / 100,
    total: Number(subtotal - appliedDiscount + tax) / 100,
    taxBreakdown: taxGroups.map(({ rate, base, tax }) => ({
      tax_rate: String(Number(rate) / 100),
      taxable_amount: String(Number(base) / 100),
      tax_amount: String(Number(tax) / 100),
    })),
  };
}
