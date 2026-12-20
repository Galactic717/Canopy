import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { AgentEvent, ModelsEvent, SettingKey } from "./protocol";

const inTauri = "__TAURI_INTERNALS__" in window;

const ROLES: { key: "hands" | "talker" | "judge"; title: string; hint: string }[] = [
  { key: "hands", title: "Руки", hint: "бачить екран і вирішує, куди натиснути" },
  { key: "talker", title: "Співрозмовник", hint: "відповідає на запитання й розбирає ваші слова" },
  { key: "judge", title: "Суддя", hint: "друга думка про ризик дії, може лише посилити перевірку" },
];

const PROFILE: Record<string, string> = {
  small: "малий",
  standard: "стандартний",
  max: "максимальний",
};

type Progress = { done: number; total: number; error?: string };

export function Models({ onClose }: { onClose: () => void }) {
  const [info, setInfo] = useState<ModelsEvent | null>(null);
  const [draft, setDraft] = useState<Partial<Record<SettingKey, string>>>({});
  const [progress, setProgress] = useState<Record<string, Progress>>({});
  const [error, setError] = useState("");

  async function refresh() {
    setError("");
    if (inTauri) {
      try {
        await invoke("models_request");
      } catch (e) {
        setError(String(e));
      }
    }
  }

  useEffect(() => {
    if (!inTauri) return;
    const off = listen<AgentEvent>("agent-event", ({ payload }) => {
      if (payload.type === "models") {
        setInfo(payload);
        setDraft({});
      } else if (payload.type === "model_progress") {
        setProgress((p) => ({
          ...p,
          [payload.id]: {
            done: payload.done,
            total: payload.total,
            error: payload.state === "error" ? payload.message : undefined,
          },
        }));
        if (payload.state === "ready") void refresh();
      } else if (payload.type === "error" && payload.message.startsWith("Налаштування")) {
        setError(payload.message);
      }
    });
    void refresh();
    return () => {
      off.then((f) => f());
    };
  }, []);

  async function save() {
    const settings = Object.fromEntries(
      Object.entries(draft).filter(([, v]) => v !== undefined && v.trim() !== ""),
    );
    if (Object.keys(settings).length === 0) return;
    setError("");
    if (inTauri) await invoke("settings_update", { settings });
  }

  async function download(id: string) {
    setProgress((p) => ({ ...p, [id]: { done: 0, total: 0 } }));
    if (inTauri) await invoke("model_download", { id });
  }

  const value = (key: SettingKey, current: string) => draft[key] ?? current;
  const changed = Object.keys(draft).length > 0;

  return (
    <section className="models" aria-label="Моделі">
      <header>
        <strong>Моделі</strong>
        <button onClick={() => void refresh()}>Оновити</button>
        <button className="stop" onClick={onClose}>
          Закрити
        </button>
      </header>

      {!info && <p>Питаю ядро про моделі…</p>}
      {error && (
        <p className="warn" role="alert">
          {error}
        </p>
      )}

      {info && (
        <>
          <p className="muted">
            Профіль: {PROFILE[info.profile] ?? info.profile} · ОЗП {info.hardware.ram_gb} ГБ ·
            відеопам'ять {info.hardware.gpu_vram_gb} ГБ
          </p>

          <h3>Сервер моделей</h3>
          <label>
            Адреса
            <input
              value={value("base_url", info.server.url)}
              onChange={(e) => setDraft((d) => ({ ...d, base_url: e.target.value }))}
            />
          </label>
          {info.server.reachable ? (
            <p className="ok">Сервер відповідає, моделей на ньому: {info.server.models.length}.</p>
          ) : (
            <p className="warn">
              Сервер не відповідає. Запустіть Ollama (або інший сервер з адресою /v1) і натисніть
              «Оновити».
            </p>
          )}

          {ROLES.map(({ key, title, hint }) => {
            const role = info.roles[key];
            const setting = `${key}_model` as SettingKey;
            const names = Array.from(new Set([role.selected, ...info.server.models]));
            return (
              <div key={key} className="role">
                <label>
                  {title} <span className="muted">({hint})</span>
                  <select
                    value={value(setting, role.selected)}
                    onChange={(e) => setDraft((d) => ({ ...d, [setting]: e.target.value }))}
                  >
                    {names.map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
                {role.served ? (
                  <p className="ok">Готова.</p>
                ) : (
                  <p className="warn">
                    Сервер не має «{role.selected}». Для Ollama:{" "}
                    <code>ollama pull {role.selected}</code>
                  </p>
                )}
                {role.recommended && role.recommended !== role.selected && (
                  <p className="muted">Для вашого профілю радимо: {role.recommended}</p>
                )}
              </div>
            );
          })}
          <button onClick={() => void save()} disabled={!changed}>
            Зберегти
          </button>

          <h3>Голос</h3>
          <p className="muted">
            Ці моделі Canopy завантажує сам і перевіряє кожен файл за хешем.
          </p>
          {info.speech.map((m) => {
            const p = progress[m.id];
            const busy = m.state === "downloading" || (p !== undefined && !p.error && m.state !== "ready");
            const pct = p && p.total ? Math.round((p.done * 100) / p.total) : 0;
            return (
              <div key={m.id} className="speech">
                <div>
                  <strong>{m.id}</strong>
                  {m.recommended && <span className="badge">радимо</span>}
                  <div className="muted">
                    {m.role === "stt" ? "розпізнавання мови" : "синтез мови"} ·{" "}
                    {m.languages.join(", ")} · {m.size_mb ? `≈${m.size_mb} МБ` : "розмір невідомий"}{" "}
                    · {m.license}
                  </div>
                  {p?.error && <div className="warn">Не вдалося: {p.error}</div>}
                </div>
                {m.state === "ready" ? (
                  <span className="ok">Завантажено</span>
                ) : busy ? (
                  <progress max={100} value={pct} aria-label={`Завантаження ${m.id}`} />
                ) : (
                  <button onClick={() => void download(m.id)}>Завантажити</button>
                )}
              </div>
            );
          })}
        </>
      )}
    </section>
  );
}
