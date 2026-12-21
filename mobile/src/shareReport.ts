import { randomUUID } from "expo-crypto";
import { Directory, File, Paths } from "expo-file-system";
import { shareAsync } from "expo-sharing";

import { downloadPanelReport } from "./api";

export async function shareReport(address: URL, session: string) {
  const { contents, filename, mime } = await downloadPanelReport(address, session);
  const folder = new Directory(Paths.cache, "servis-raporlari", randomUUID());
  folder.create({ idempotent: true, intermediates: true });
  try {
    const file = new File(folder, filename);
    file.create();
    file.write(contents);
    await shareAsync(file.uri, { mimeType: mime, dialogTitle: filename });
  } catch (error) {
    try { if (folder.exists) folder.delete(); } catch { /* System cache cleanup also applies. */ }
    throw error;
  }
}
