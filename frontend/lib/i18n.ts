/**
 * User-visible strings (TR-INT-06).
 *
 * One flat dictionary per locale, keyed by short dot-separated names. `ms` is
 * typed as the exact key set of `en`, so adding an English string without a
 * Bahasa Melayu counterpart is a compile error, not a runtime `undefined`.
 *
 * Values never depend on a live translation service: the pilot is bilingual
 * English/Bahasa Melayu and ships both dictionaries in the bundle.
 *
 * Rule 7 of AI_CODING_RULES lives here too: the "simulated", "cached", "mock" and
 * "estimate" labels are dictionary entries, so no component can quietly drop one.
 */

export type Locale = "en" | "ms";

const en = {
  // -- provenance labels (AI_CODING_RULES rule 7) ---------------------------
  "label.simulated": "Simulated",
  "label.cached": "Cached",
  "label.mock": "Mock",
  "label.modelEstimate": "model estimate",
  "label.simulatedForecast": "Simulated forecast",
  "label.liveStream": "Live stream",

  // -- connection state ----------------------------------------------------
  "conn.connecting": "Connecting…",
  "conn.open": "Live",
  "conn.closed": "Connection lost, not a machine fault",
  "conn.retrying": "Reconnecting…",
  "conn.stream": "Readings",
  "conn.issues": "Issues",
  "conn.network": "Network",

  // -- app shell -----------------------------------------------------------
  "app.name": "PetirPulse",
  "app.tagline": "Plant-room maintenance, ranked by evidence",
  "app.nav.ranked": "Ranked issues",
  "app.nav.demo": "Demo controls",
  "app.simulatedNotice": "All sensor data on this screen is simulated.",

  // -- storm (FR-STM-01..02) ----------------------------------------------
  "storm.headline.in": "Thunderstorm expected in {minutes} min",
  "storm.headline.active": "Thunderstorm in progress",
  "storm.headline.unknown": "Thunderstorm expected — time unknown",
  "storm.noPrecautions": "No precautions needed right now.",
  "storm.startedNote": "Storm has started — these precautions are for the next one.",
  "storm.window": "Storm window {start} to {end}",

  // -- dose and SPD (FR-SG-08) --------------------------------------------
  "dose.cumulative": "Cumulative, not a spot reading",
  "dose.used": "{pct}% used",
  "dose.title": "Surge dose",
  "dose.unit": "dose units",
  "spd.remainingLife": "SPD {spdId} remaining life",
  "spd.warningAt": "Warning at {pct}%",
  "spd.criticalAt": "Critical at {pct}%",
  "spd.notConfigured": "No SPD mapped to this asset",
  "spd.consumedUnknown": "SPD consumption not known yet",

  // -- status words (FR-UI-07: always paired with an icon) -----------------
  "status.ok": "OK",
  "status.warning": "Warning",
  "status.critical": "Critical",
  "status.unknown": "Unknown",
  "status.trusted": "Trusted",
  "status.suspect": "Suspect",
  "status.untrusted": "Untrusted",

  // -- issue kinds and statuses --------------------------------------------
  "kind.DRIFT": "Drift",
  "kind.VIBRATION": "Vibration",
  "kind.SURGE": "Surge",
  "kind.SENSOR": "Sensor",
  "kind.LINK": "Link",
  "issue.status.AWAITING_TRIAL": "Awaiting trial",
  "issue.status.RESOLVED": "Resolved",
  "issue.status.REJECTED": "Rejected",
  "issue.awaitingTrial": "Awaiting trial",
  "issue.reviewFlag": "Needs human review",

  // -- ranked list (FR-UI-01, FR-RK-06) ------------------------------------
  "ranked.title": "Ranked assets",
  "ranked.subtitle": "Assets ordered by priority score, highest first.",
  "ranked.empty": "No open issues. Nothing needs attention right now.",
  "ranked.emptyHint": "Start a scenario from the demo controls to see the list move.",
  "ranked.count": "{count} open",
  "ranked.position": "#{position}",
  "ranked.score": "Priority score",
  "ranked.component.failureRisk": "Failure risk",
  "ranked.component.tenantImpact": "Tenant impact",
  "ranked.component.energyWaste": "Energy waste",
  "ranked.timeLeft": "Time to failure",
  "ranked.timeLeft.unknown": "No projection",
  "ranked.timeLeft.range": "{low}–{high} days",
  "ranked.timeLeft.days": "{days} days",
  "ranked.recommendedAction": "Recommended action",
  "ranked.recommendedAction.pending": "Set after the trial",
  "ranked.why": "Why ranked here",
  "ranked.why.top": "Top of the list because {reason}.",
  "ranked.why.lead": "{component} is the largest contributor at {pct}%.",
  "ranked.why.unavailable": "Ranking weights were not returned, so this position cannot be explained.",
  "ranked.excess": "Excess power",
  "ranked.openAsset": "Open {asset}",

  // -- ledger strip (FR-UI-01, FR-SUS-02) ---------------------------------
  "ledger.title": "Sustainability ledger",
  "ledger.notAvailable": "Not computed yet",
  "ledger.estimate": "estimate",
  "ledger.emissionFactor": "Emission factor",
  "ledger.emissionFactor.notConfigured": "emission factor not configured",

  // -- asset screen (FR-UI-02) --------------------------------------------
  "asset.back": "Back to ranked list",
  "asset.notFound": "Asset {asset} is not configured.",
  "asset.rated": "Rated {kw} kW",
  "asset.criticality": "Criticality {value}",
  "asset.age": "{years} years old",
  "asset.chart.title": "Actual vs expected power",
  "asset.chart.subtitle": "Residual = actual − expected. Startup hours are shaded and excluded from the baseline.",
  "asset.chart.actual": "Actual power",
  "asset.chart.expected": "Expected power",
  "asset.chart.band": "{k}σ band",
  "asset.chart.startup": "Startup hour",
  "asset.chart.noBand": "No residual band drawn: the edge has not published a training sigma for this asset.",
  "asset.chart.noExpected": "No expected values yet: the baseline is still training.",
  "asset.chart.empty": "No readings stored for this asset yet.",
  "asset.sensors.title": "Sensor health",
  "asset.sensors.empty": "No sensor reports stored for this asset yet.",
  "asset.sensors.reasons": "Reasons",
  "asset.sensors.noReasons": "No reasons reported",
  "asset.sensors.range": "Range {min}–{max}",
  "asset.surge.title": "Surge history",
  "surge.caption": "Recent surge events, newest first. Dose values are model estimates.",
  "surge.class.LIGHTNING_SURGE": "Lightning surge",
  "surge.class.MOTOR_STARTUP": "Motor startup",
  "surge.class.UNKNOWN": "Unknown",
  "surge.col.time": "Time",
  "surge.col.asset": "Asset",
  "surge.col.class": "Class",
  "surge.col.peakV": "Peak V",
  "surge.col.dose": "Dose added",
  "surge.summary": "{total} shown · {lightning} lightning · {motor} startup · {unknown} unknown",
  "surge.unknownToReview": "{count} unknown surges to review",
  "surge.empty": "No surges recorded yet.",
  "surge.olderNotShown": "{count} older rows not shown",
  "surge.doseSr": " dose units, model estimate",

  // -- triage --------------------------------------------------------------
  "triage.title": "Assets affected by the storm",
  "triage.empty": "No assets recorded dose in this storm.",
  "triage.dose": "{dose} dose",

  // -- actions -------------------------------------------------------------
  "action.switchToUps": "Switch servers to UPS",
  "action.prepareGenerators": "Prepare generators",
  "action.checkSpd": "Check {spdId} ({pct}% used)",

  // -- demo control panel (FR-UI-06) --------------------------------------
  "demo.title": "Demo control panel",
  "demo.subtitle": "Drives the simulator directly. Not linked from any navigation — open it by URL.",
  "demo.openCoreApi": "Open the core API docs",
  "demo.simTagHint": "Every value on this page comes from the simulator, not field hardware.",
  "demo.clock": "Clock",
  "demo.clock.now": "Now",
  "demo.clock.speed": "Speed",
  "demo.clock.playing": "Playing",
  "demo.clock.scenario": "Scenario",
  "demo.clock.day": "day {day} of {of}",
  "demo.play": "Play",
  "demo.pause": "Pause",
  "demo.fastForward": "Fast-forward +14 days",
  "demo.reset": "Reset",
  "demo.scenarios": "Scenarios",
  "demo.scenario.select": "Scenario",
  "demo.scenario.start": "Start selected scenario",
  "demo.storm.start": "Start storm",
  "demo.fault.title": "Fault injection",
  "demo.fault.select": "Fault",
  "demo.fault.inject": "Inject fault",
  "demo.fault.hint": "Injects a fault into the asset's simulated signal from now on.",
  "demo.links": "Links",
  "demo.link.node": "Node",
  "demo.link.drop": "Drop link",
  "demo.link.restore": "Restore link",
  "demo.link.state": "State",
  "demo.working": "Working…",
  "demo.ok": "Done",
  "demo.stale": "values above may be stale",

  // -- dashboard shell (sidebar, summary cards, table) ---------------------
  "nav.rankedAssets": "Ranked assets",
  "nav.assets": "Assets",
  "nav.connections": "Live connections",
  "summary.totalAssets": "Total assets",
  "summary.assetsWithIssues": "Assets with open issues",
  "summary.untrustedSensors": "Untrusted sensors",
  "summary.openWorkOrders": "Open work orders",
  "summary.awaitingStream": "Waiting for live readings",
  "donut.title": "Assets by status",
  "donut.total": "Assets",
  "issues.active": "Active issues",
  "issues.empty": "No open issues.",
  "issues.moreNotShown": "{count} more not shown",
  "workOrders.recent": "Recent work orders",
  "workOrders.created": "Created {date}",
  "table.search": "Search assets",
  "table.searchPlaceholder": "Search by asset, type or issue",
  "table.col.rank": "Rank",
  "table.col.asset": "Asset",
  "table.col.status": "Status",
  "table.col.mainIssue": "Main issue",
  "table.col.sensorTrust": "Sensor trust",
  "table.noMatch": "No assets match your search.",
  "table.noAssets": "No assets are configured.",
  "table.noIssue": "No open issue",
  "table.trustPending": "Not known yet",
  "table.score": "Score {score}",

  // -- asset screen: issues and work orders -------------------------------
  "asset.issues.title": "Issues",
  "asset.issues.empty": "No open issues for this asset.",
  "asset.workOrders.title": "Work orders",
  "asset.workOrders.empty": "No work orders for this asset.",
  "asset.sensors.channels": "Sensor channels",
  "workOrder.state.OPEN": "Open",
  "workOrder.state.IN_PROGRESS": "In progress",
  "workOrder.state.FIXED": "Fixed",
  "workOrder.state.CLOSED": "Closed",
  "workOrder.state.REJECTED": "Rejected",
  "workOrder.number": "Work order #{id}",

  // -- generic -------------------------------------------------------------
  "error.generic": "Something went wrong. Nothing was changed.",
  "error.offline": "Backend unreachable. Data on screen may be stale.",
  "error.loadFailed": "Could not load this view.",
  "error.retry": "Retry",
  "empty.none": "Nothing to show yet.",
  "common.loading": "Loading…",
  "common.dash": "—",
};

export type MessageKey = keyof typeof en;

const ms: Record<MessageKey, string> = {
  // -- provenance labels ---------------------------------------------------
  "label.simulated": "Simulasi",
  "label.cached": "Disimpan dalam cache",
  "label.mock": "Mock",
  "label.modelEstimate": "anggaran model",
  "label.simulatedForecast": "Ramalan simulasi",
  "label.liveStream": "Strim langsung",

  // -- connection state ----------------------------------------------------
  "conn.connecting": "Menyambung…",
  "conn.open": "Langsung",
  "conn.closed": "Sambungan terputus, bukan kerosakan mesin",
  "conn.retrying": "Menyambung semula…",
  "conn.stream": "Bacaan",
  "conn.issues": "Isu",
  "conn.network": "Rangkaian",

  // -- app shell -----------------------------------------------------------
  "app.name": "PetirPulse",
  "app.tagline": "Penyelenggaraan bilik loji, disusun mengikut bukti",
  "app.nav.ranked": "Isu tersusun",
  "app.nav.demo": "Kawalan demo",
  "app.simulatedNotice": "Semua data sensor di skrin ini adalah simulasi.",

  // -- storm ---------------------------------------------------------------
  "storm.headline.in": "Ribut petir dijangka dalam {minutes} min",
  "storm.headline.active": "Ribut petir sedang berlaku",
  "storm.headline.unknown": "Ribut petir dijangka — masa belum diketahui",
  "storm.noPrecautions": "Tiada langkah berjaga-jaga diperlukan sekarang.",
  "storm.startedNote": "Ribut sudah bermula — langkah ini untuk ribut seterusnya.",
  "storm.window": "Tetingkap ribut {start} hingga {end}",

  // -- dose and SPD --------------------------------------------------------
  "dose.cumulative": "Terkumpul, bukan bacaan seketika",
  "dose.used": "{pct}% telah digunakan",
  "dose.title": "Dos lonjakan",
  "dose.unit": "unit dos",
  "spd.remainingLife": "Baki hayat SPD {spdId}",
  "spd.warningAt": "Amaran pada {pct}%",
  "spd.criticalAt": "Kritikal pada {pct}%",
  "spd.notConfigured": "Tiada SPD dipetakan ke aset ini",
  "spd.consumedUnknown": "Penggunaan SPD belum diketahui",

  // -- status words --------------------------------------------------------
  "status.ok": "Baik",
  "status.warning": "Amaran",
  "status.critical": "Kritikal",
  "status.unknown": "Tidak diketahui",
  "status.trusted": "Dipercayai",
  "status.suspect": "Diragui",
  "status.untrusted": "Tidak dipercayai",

  // -- issue kinds and statuses -------------------------------------------
  "kind.DRIFT": "Hanyutan",
  "kind.VIBRATION": "Getaran",
  "kind.SURGE": "Lonjakan",
  "kind.SENSOR": "Sensor",
  "kind.LINK": "Pautan",
  "issue.status.AWAITING_TRIAL": "Menunggu perbicaraan",
  "issue.status.RESOLVED": "Selesai",
  "issue.status.REJECTED": "Ditolak",
  "issue.awaitingTrial": "Menunggu perbicaraan",
  "issue.reviewFlag": "Perlu semakan manusia",

  // -- ranked list ---------------------------------------------------------
  "ranked.title": "Aset tersusun",
  "ranked.subtitle": "Aset disusun mengikut skor keutamaan, tertinggi dahulu.",
  "ranked.empty": "Tiada isu terbuka. Tiada yang perlu perhatian sekarang.",
  "ranked.emptyHint": "Mulakan senario dari kawalan demo untuk melihat senarai bergerak.",
  "ranked.count": "{count} terbuka",
  "ranked.position": "#{position}",
  "ranked.score": "Skor keutamaan",
  "ranked.component.failureRisk": "Risiko kegagalan",
  "ranked.component.tenantImpact": "Impak penyewa",
  "ranked.component.energyWaste": "Pembaziran tenaga",
  "ranked.timeLeft": "Masa hingga gagal",
  "ranked.timeLeft.unknown": "Tiada unjuran",
  "ranked.timeLeft.range": "{low}–{high} hari",
  "ranked.timeLeft.days": "{days} hari",
  "ranked.recommendedAction": "Tindakan disyorkan",
  "ranked.recommendedAction.pending": "Ditetapkan selepas perbicaraan",
  "ranked.why": "Mengapa di kedudukan ini",
  "ranked.why.top": "Di kedudukan teratas kerana {reason}.",
  "ranked.why.lead": "{component} ialah penyumbang terbesar pada {pct}%.",
  "ranked.why.unavailable": "Wajaran pemeringkatan tidak dikembalikan, jadi kedudukan ini tidak dapat dijelaskan.",
  "ranked.excess": "Kuasa berlebihan",
  "ranked.openAsset": "Buka {asset}",

  // -- ledger strip --------------------------------------------------------
  "ledger.title": "Lejar kelestarian",
  "ledger.notAvailable": "Belum dikira",
  "ledger.estimate": "anggaran",
  "ledger.emissionFactor": "Faktor pelepasan",
  "ledger.emissionFactor.notConfigured": "faktor pelepasan tidak dikonfigurasikan",

  // -- asset screen --------------------------------------------------------
  "asset.back": "Kembali ke senarai tersusun",
  "asset.notFound": "Aset {asset} tidak dikonfigurasikan.",
  "asset.rated": "Berkadar {kw} kW",
  "asset.criticality": "Kritikaliti {value}",
  "asset.age": "Berumur {years} tahun",
  "asset.chart.title": "Kuasa sebenar berbanding dijangka",
  "asset.chart.subtitle": "Residu = sebenar − dijangka. Jam permulaan dihitamkan dan dikecualikan daripada garis dasar.",
  "asset.chart.actual": "Kuasa sebenar",
  "asset.chart.expected": "Kuasa dijangka",
  "asset.chart.band": "Jalur {k}σ",
  "asset.chart.startup": "Jam permulaan",
  "asset.chart.noBand": "Tiada jalur residu dilukis: edge belum menerbitkan sigma latihan untuk aset ini.",
  "asset.chart.noExpected": "Tiada nilai dijangka lagi: garis dasar masih dalam latihan.",
  "asset.chart.empty": "Tiada bacaan disimpan untuk aset ini lagi.",
  "asset.sensors.title": "Kesihatan sensor",
  "asset.sensors.empty": "Tiada laporan sensor disimpan untuk aset ini lagi.",
  "asset.sensors.reasons": "Sebab",
  "asset.sensors.noReasons": "Tiada sebab dilaporkan",
  "asset.sensors.range": "Julat {min}–{max}",
  "asset.surge.title": "Sejarah lonjakan",
  "surge.caption": "Kejadian lonjakan terkini, terbaru dahulu. Nilai dos ialah anggaran model.",
  "surge.class.LIGHTNING_SURGE": "Lonjakan kilat",
  "surge.class.MOTOR_STARTUP": "Permulaan motor",
  "surge.class.UNKNOWN": "Tidak diketahui",
  "surge.col.time": "Masa",
  "surge.col.asset": "Aset",
  "surge.col.class": "Kelas",
  "surge.col.peakV": "V puncak",
  "surge.col.dose": "Dos ditambah",
  "surge.summary": "{total} dipaparkan · {lightning} kilat · {motor} permulaan · {unknown} tidak diketahui",
  "surge.unknownToReview": "{count} lonjakan tidak diketahui untuk disemak",
  "surge.empty": "Tiada lonjakan direkodkan lagi.",
  "surge.olderNotShown": "{count} baris lama tidak dipaparkan",
  "surge.doseSr": " unit dos, anggaran model",

  // -- triage --------------------------------------------------------------
  "triage.title": "Aset terjejas oleh ribut",
  "triage.empty": "Tiada aset merekodkan dos dalam ribut ini.",
  "triage.dose": "{dose} dos",

  // -- actions -------------------------------------------------------------
  "action.switchToUps": "Tukar pelayan ke UPS",
  "action.prepareGenerators": "Sediakan penjana",
  "action.checkSpd": "Periksa {spdId} ({pct}% digunakan)",

  // -- demo control panel --------------------------------------------------
  "demo.title": "Panel kawalan demo",
  "demo.subtitle": "Mengawal simulator secara terus. Tiada pautan dalam navigasi — buka melalui URL.",
  "demo.openCoreApi": "Buka dokumentasi API teras",
  "demo.simTagHint": "Semua nilai di halaman ini datang dari simulator, bukan perkakasan sebenar.",
  "demo.clock": "Jam",
  "demo.clock.now": "Sekarang",
  "demo.clock.speed": "Kelajuan",
  "demo.clock.playing": "Sedang berjalan",
  "demo.clock.scenario": "Senario",
  "demo.clock.day": "hari {day} daripada {of}",
  "demo.play": "Main",
  "demo.pause": "Jeda",
  "demo.fastForward": "Maju pantas +14 hari",
  "demo.reset": "Tetap semula",
  "demo.scenarios": "Senario",
  "demo.scenario.select": "Senario",
  "demo.scenario.start": "Mulakan senario terpilih",
  "demo.storm.start": "Mulakan ribut",
  "demo.fault.title": "Suntikan kerosakan",
  "demo.fault.select": "Kerosakan",
  "demo.fault.inject": "Suntik kerosakan",
  "demo.fault.hint": "Menyuntik kerosakan ke dalam isyarat simulasi aset dari sekarang.",
  "demo.links": "Pautan",
  "demo.link.node": "Nod",
  "demo.link.drop": "Putuskan pautan",
  "demo.link.restore": "Pulihkan pautan",
  "demo.link.state": "Keadaan",
  "demo.working": "Sedang memproses…",
  "demo.ok": "Selesai",
  "demo.stale": "nilai di atas mungkin lapuk",

  // -- dashboard shell (sidebar, summary cards, table) ---------------------
  "nav.rankedAssets": "Aset tersusun",
  "nav.assets": "Aset",
  "nav.connections": "Sambungan langsung",
  "summary.totalAssets": "Jumlah aset",
  "summary.assetsWithIssues": "Aset dengan isu terbuka",
  "summary.untrustedSensors": "Sensor tidak dipercayai",
  "summary.openWorkOrders": "Arahan kerja terbuka",
  "summary.awaitingStream": "Menunggu bacaan langsung",
  "donut.title": "Aset mengikut status",
  "donut.total": "Aset",
  "issues.active": "Isu aktif",
  "issues.empty": "Tiada isu terbuka.",
  "issues.moreNotShown": "{count} lagi tidak dipaparkan",
  "workOrders.recent": "Arahan kerja terkini",
  "workOrders.created": "Dicipta {date}",
  "table.search": "Cari aset",
  "table.searchPlaceholder": "Cari mengikut aset, jenis atau isu",
  "table.col.rank": "Kedudukan",
  "table.col.asset": "Aset",
  "table.col.status": "Status",
  "table.col.mainIssue": "Isu utama",
  "table.col.sensorTrust": "Kepercayaan sensor",
  "table.noMatch": "Tiada aset sepadan dengan carian anda.",
  "table.noAssets": "Tiada aset dikonfigurasikan.",
  "table.noIssue": "Tiada isu terbuka",
  "table.trustPending": "Belum diketahui",
  "table.score": "Skor {score}",

  // -- asset screen: issues and work orders -------------------------------
  "asset.issues.title": "Isu",
  "asset.issues.empty": "Tiada isu terbuka untuk aset ini.",
  "asset.workOrders.title": "Arahan kerja",
  "asset.workOrders.empty": "Tiada arahan kerja untuk aset ini.",
  "asset.sensors.channels": "Saluran sensor",
  "workOrder.state.OPEN": "Terbuka",
  "workOrder.state.IN_PROGRESS": "Sedang berjalan",
  "workOrder.state.FIXED": "Dibaiki",
  "workOrder.state.CLOSED": "Ditutup",
  "workOrder.state.REJECTED": "Ditolak",
  "workOrder.number": "Arahan kerja #{id}",

  // -- generic -------------------------------------------------------------
  "error.generic": "Ralat berlaku. Tiada apa-apa diubah.",
  "error.offline": "Backend tidak dapat dihubungi. Data di skrin mungkin lapuk.",
  "error.loadFailed": "Tidak dapat memuatkan paparan ini.",
  "error.retry": "Cuba lagi",
  "empty.none": "Belum ada apa-apa untuk dipaparkan.",
  "common.loading": "Memuatkan…",
  "common.dash": "—",
};

export const dictionaries: Record<Locale, Record<MessageKey, string>> = { en, ms };

export const DEFAULT_LOCALE: Locale = "en";

export type MessageParams = Record<string, string | number>;

/**
 * Replace `{name}` placeholders with the matching param.
 *
 * A missing param leaves the placeholder visible on purpose: a half-rendered
 * sentence is easier to spot in review than a silently dropped value.
 */
export function interpolate(template: string, params?: MessageParams): string {
  if (params === undefined) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = params[name];
    return value === undefined ? match : String(value);
  });
}

export function translate(
  key: MessageKey,
  params?: MessageParams,
  locale: Locale = DEFAULT_LOCALE,
): string {
  const template = dictionaries[locale][key] ?? dictionaries[DEFAULT_LOCALE][key];
  return interpolate(template, params);
}

/**
 * `t` for the default locale.
 *
 * Deliberately not a module-level mutable "current locale": React 19 renders
 * the same tree on the server and the client, and a global would desynchronise
 * the two. Locale is passed in when it differs from the default.
 */
export function t(key: MessageKey, params?: MessageParams): string {
  return translate(key, params, DEFAULT_LOCALE);
}

/** A typed key lookup for values that come from the wire, e.g. an issue kind. */
export function tKey(key: string, params?: MessageParams): string {
  const known = key as MessageKey;
  return known in dictionaries[DEFAULT_LOCALE] ? t(known, params) : key;
}
