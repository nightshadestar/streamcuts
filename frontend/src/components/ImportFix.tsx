// 1.2.78: a YouTube link that can't be downloaded never just fails: the error box offers the fix
// that matches the reason (backend/sharkyclips/ytdlp_tool.py): the bot check -> use the sign-in of
// your own browser, an outdated download tool -> update it in one click, and always "drop the file".
import { useEffect, useId, useState } from "react";
import { ApiError, importApi, type YoutubeImport } from "../api";
import { useI18n } from "../i18n";
import { useToast } from "../toast";
import { Icon } from "./Icons";

export const IMPORT_FIX_CODES = ["yt_bot_check", "yt_cookies_failed", "login_required", "yt_tool_outdated"];

const BROWSER_NAMES: Record<string, string> = {
  firefox: "Firefox",
  chrome: "Google Chrome",
  edge: "Microsoft Edge",
  brave: "Brave",
  opera: "Opera",
  vivaldi: "Vivaldi",
  chromium: "Chromium",
};

export function browserName(b: string) {
  return BROWSER_NAMES[b] ?? b;
}

/** The browser picker (shared by the error box and Settings). */
export function BrowserSignIn({ value, onChange, id }: { value: string; onChange: (b: string) => void; id: string }) {
  const { t } = useI18n();
  return (
    <select id={id} className="select" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("ytfix.browser_off")}</option>
      {Object.keys(BROWSER_NAMES).map((b) => (
        <option key={b} value={b}>
          {browserName(b)}
          {b === "firefox" ? ` (${t("ytfix.works_best")})` : ""}
        </option>
      ))}
    </select>
  );
}

export function ImportFix({ code, onRetry, onPickFile }: { code: string | null; onRetry?: () => void; onPickFile?: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const [cfg, setCfg] = useState<YoutubeImport | null>(null);
  const [browser, setBrowser] = useState("firefox");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!code || !IMPORT_FIX_CODES.includes(code)) return;
    importApi
      .youtube()
      .then((c) => {
        setCfg(c);
        if (c.browser) setBrowser(c.browser);
      })
      .catch(() => {});
  }, [code]);

  if (!code || !IMPORT_FIX_CODES.includes(code)) return null;
  const fail = (e: unknown) => toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });

  const useBrowser = async () => {
    setBusy(true);
    try {
      setCfg(await importApi.saveYoutube({ browser }));
      toast({ kind: "ok", text: t("ytfix.browser_saved", { browser: browserName(browser) }) });
      onRetry?.();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const updateTool = async () => {
    setBusy(true);
    try {
      const r = await importApi.updateTool();
      toast({ kind: "ok", text: r.changed ? t("ytfix.tool_updated", { v: r.after ?? "" }) : t("ytfix.tool_current", { v: r.after ?? "" }) });
      onRetry?.();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const tool = code === "yt_tool_outdated";
  return (
    <div className="import-fix" data-code={code}>
      {tool ? (
        <div className="import-fix-row">
          <button type="button" className="btn btn-primary btn-sm" onClick={updateTool} disabled={busy}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.update_tool")}
          </button>
          {cfg?.tool_version && <span className="muted small">{t("ytfix.tool_version", { v: cfg.tool_version })}</span>}
        </div>
      ) : (
        <div className="import-fix-row">
          <label htmlFor={sel} className="field-label">
            {t("ytfix.browser_label")}
          </label>
          <BrowserSignIn id={sel} value={browser} onChange={setBrowser} />
          <button type="button" className="btn btn-primary btn-sm" onClick={useBrowser} disabled={busy || !browser}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.use_and_retry")}
          </button>
        </div>
      )}
      {!tool && <p className="muted small">{t("ytfix.browser_note")}</p>}
      {onPickFile && (
        <button type="button" className="btn btn-sm" onClick={onPickFile}>
          <Icon name="upload" size={14} />
          {t("ytfix.drop_file")}
        </button>
      )}
    </div>
  );
}

/** Settings > YouTube links: the browser sign-in, a cookies.txt, the download tool's version. */
export function YoutubeLinksCard() {
  const { t } = useI18n();
  const toast = useToast();
  const sel = useId();
  const fileId = useId();
  const [cfg, setCfg] = useState<YoutubeImport | null>(null);
  const [file, setFile] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    importApi
      .youtube()
      .then((c) => {
        setCfg(c);
        setFile(c.file);
      })
      .catch(() => {});
  }, []);
  const fail = (e: unknown) => toast({ kind: "err", text: e instanceof ApiError ? e.message : String(e), hint: e instanceof ApiError ? e.hint ?? undefined : undefined });
  const save = async (body: { browser?: string; file?: string }) => {
    try {
      const c = await importApi.saveYoutube(body);
      setCfg(c);
      setFile(c.file);
      toast({ kind: "ok", text: t("common.saved") });
    } catch (e) {
      fail(e);
    }
  };
  const updateTool = async () => {
    setBusy(true);
    try {
      const r = await importApi.updateTool();
      setCfg(r);
      toast({ kind: "ok", text: r.changed ? t("ytfix.tool_updated", { v: r.after ?? "" }) : t("ytfix.tool_current", { v: r.after ?? "" }) });
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card setting" id="youtube-links">
      <div>
        <h2>{t("ytfix.card_title")}</h2>
        <p>{t("ytfix.card_desc")}</p>
      </div>
      <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
        <label htmlFor={sel} className="field-label">
          {t("ytfix.browser_label")}
        </label>
        {cfg && <BrowserSignIn id={sel} value={cfg.browser} onChange={(b) => void save({ browser: b })} />}
        <p className="muted small">{t("ytfix.browser_note")}</p>
        <label htmlFor={fileId} className="field-label">
          {t("ytfix.file_label")}
        </label>
        <div className="row" style={{ display: "flex", gap: 8 }}>
          <input
            id={fileId}
            className="input"
            dir="ltr"
            placeholder="C:\Users\...\cookies.txt"
            value={file}
            onChange={(e) => setFile(e.target.value)}
          />
          <button type="button" className="btn btn-sm" onClick={() => void save({ file })} disabled={!cfg || file === cfg.file}>
            {t("common.save")}
          </button>
        </div>
        <div className="import-fix-row">
          <button type="button" className="btn btn-sm" onClick={updateTool} disabled={busy}>
            {busy ? <span className="spinner" style={{ borderTopColor: "currentColor" }} /> : <Icon name="refresh" size={14} />}
            {t("ytfix.update_tool")}
          </button>
          {cfg?.tool_version && <span className="muted small">{t("ytfix.tool_version", { v: cfg.tool_version })}</span>}
        </div>
      </div>
    </section>
  );
}
