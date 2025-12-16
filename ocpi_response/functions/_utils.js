
export function ocpiTimestamp(d = new Date()) {
    // Format similar to the sample you were sent (ISO, microseconds, +00:00)
    const iso = d.toISOString();                 // e.g. 2025-12-12T14:41:00.965Z
    const m = iso.match(/^(.*\.\d{3})Z$/);
    const base = m ? m[1] : iso.replace('Z', '');
    return `${base}000+00:00`;                   // -> 2025-12-12T14:41:00.965000+00:00
}
  