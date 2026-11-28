// The installer's tag record (§4.3), checked as the camera checks it, before it is written.
export type TagForm = { ssid: string; pass: string; sec: "psk" | "open"; cooldown: number; tick: number };

const TAG_BYTES = 160; // the camera reads at most this much of the tag

export function tagRecord(form: TagForm): { record: string } | { error: string } {
  if (/[\r\n]/.test(form.ssid)) return { error: "The network name cannot hold a line break." };
  if (/[\r\n]/.test(form.pass)) return { error: "The passphrase cannot hold a line break." };
  // The camera trims each value; check and write what it will read.
  const f = { ...form, ssid: form.ssid.trim(), pass: form.pass.trim() };
  if (f.ssid.length < 1 || f.ssid.length > 32) return { error: "A network name of 1 to 32 characters." };
  if (f.sec === "psk" && (f.pass.length < 1 || f.pass.length > 63))
    return { error: "A secured network needs a passphrase of 1 to 63 characters." };
  if (!Number.isInteger(f.cooldown) || f.cooldown < 0 || f.cooldown > 3600) return { error: "A rest of 0 to 3,600 seconds." };
  if (!Number.isInteger(f.tick) || (f.tick !== 0 && (f.tick < 60 || f.tick > 86400)))
    return { error: "A frame every 60 to 86,400 seconds, or 0 for none." };
  const lines = [`v=1`, `ssid=${f.ssid}`];
  if (f.sec === "psk") lines.push(`pass=${f.pass}`);
  lines.push(`sec=${f.sec}`, `cooldown=${f.cooldown}`, `tick=${f.tick}`);
  const record = lines.join("\n") + "\n";
  if (new TextEncoder().encode(record).length > TAG_BYTES) return { error: "The record must fit the tag's 160 bytes." };
  return { record };
}
