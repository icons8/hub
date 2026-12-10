// The shell's texts: the mobile.* keys of the core's catalogs (i18n/<lang>.json), copied into shell/i18n.json by
// tools/i18n.mjs at the build. No key in a language — the English text; none in English either — the key itself, as
// the core does (core/i18n.py).

// the catalog's language for the phone's wishes ("ru-RU", "pt-BR", "zh-Hans-CN"): the exact one, then its first part
export function pickLang(have, wishes) {
  const set = new Set(have);
  for (const w of wishes || []) {
    if (typeof w !== "string") continue;
    const parts = w.split(/[-_]/);
    const tries = [w, `${parts[0]}-${(parts.at(-1) || "").toUpperCase()}`, parts[0].toLowerCase()];
    if (parts[0].toLowerCase() === "zh") tries.unshift("zh-CN");
    for (const x of tries) if (set.has(x)) return x;
  }
  return "en";
}

// the writing direction of a catalog language, as the core gives it to the hub's page (core/i18n.py RTL, direction)
export const RTL = ["ar", "fa", "he", "ur"];
export function dirOf(lang) {
  return RTL.includes(String(lang || "").split(/[-_]/)[0].toLowerCase()) ? "rtl" : "ltr";
}

export function t(catalog, lang, key, vars = {}) {
  const text = catalog?.[lang]?.[key] ?? catalog?.en?.[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
}
