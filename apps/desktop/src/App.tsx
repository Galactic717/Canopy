import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { Models } from "./Models";
import type { Action, AgentEvent, Permissions } from "./protocol";

type Line = { who: "user" | "agent" | "system"; text: string };
type Pending = Extract<AgentEvent, { type: "confirm_request" }>;

const inTauri = "__TAURI_INTERNALS__" in window;

function describe(action: Action): string {
  const t = action.target;
  const where = t?.name ? ` «${t.name}»` : t?.x !== undefined ? ` (${Math.round(t.x)}, ${Math.round(t.y ?? 0)})` : "";
  switch (action.kind) {
    case "type":
      return `Вводжу текст`;
    case "key":
      return `Натискаю ${action.keys?.join("+")}`;
    case "open_app":
      return `Відкриваю ${action.app}`;
    case "scroll":
      return "Прокручую";
    case "wait":
      return "Чекаю";
    default:
      return `${action.kind}${where}`;
  }
}

// Reasons from the core's policy, in plain Ukrainian.
const WHY: Record<string, string> = {
  "the text did not come from you": "цього тексту не було у ваших словах",
  "key chord that commits or deletes": "ця комбінація клавіш надсилає або видаляє",
  "judge raised the level": "модель-суддя вважає дію ризикованою",
};

const STOP_REASONS: Record<string, string> = {
  user_hotkey: "подвійний Esc",
  user_button: "кнопка Стоп",
  user_input: "ваша відповідь",
  policy: "правила безпеки",
  error: "помилка",
  done: "завдання виконано",
  step_limit: "ліміт кроків",
};

export function App() {
  const [lines, setLines] = useState<Line[]>([
    {
      who: "system",
      text: "Запускаю ядро. Перший запуск після встановлення може тривати кілька хвилин: Canopy готує Python і пакети.",
    },
  ]);
  const [showModels, setShowModels] = useState(false);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [running, setRunning] = useState(false);
  const [perms, setPerms] = useState<Permissions | null>(null);
  const [voice, setVoice] = useState<{ state: string; message: string } | null>(null);
  const [talking, setTalking] = useState(false);
  const [lastStep, setLastStep] = useState<string>("");

  async function checkPermissions() {
    if (inTauri) setPerms(await invoke<Permissions>("permissions"));
  }

  useEffect(() => {
    void checkPermissions();
    const timer = setInterval(() => void checkPermissions(), 3000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!inTauri) return;
    const off = listen<AgentEvent>("agent-event", ({ payload }) => {
      switch (payload.type) {
        case "ready":
          setLines((l) => [
            ...l,
            { who: "system", text: `Ядро ${payload.version} готове, профіль ${payload.profile}` },
          ]);
          break;
        case "metrics": {
          const s = (ms: number | null) => (ms === null ? "–" : (ms / 1000).toFixed(1));
          setLastStep(
            `крок ${payload.step}: ${s(payload.total_ms)} с (знімок ${s(payload.look_ms)}, модель ${s(payload.think_ms)}, дія ${s(payload.act_ms)})`,
          );
          break;
        }
        case "transcript":
          setRunning(true);
          setLines((l) => [...l, { who: "user", text: payload.text }]);
          break;
        case "voice":
          setVoice({ state: payload.state, message: payload.message });
          if (payload.state === "off") {
            setLines((l) => [...l, { who: "system", text: payload.message }]);
          }
          break;
        case "error":
          setLines((l) => [...l, { who: "system", text: `Помилка: ${payload.message}` }]);
          break;
        case "action_request":
          setLines((l) => [
            ...l,
            {
              who: "system",
              text: describe(payload.action) + (payload.risk === "sensitive" ? " (підтверджено)" : ""),
            },
          ]);
          break;
        case "action_result":
          if (!payload.ok) {
            setLines((l) => [
              ...l,
              { who: "system", text: `Дію ${payload.action_id} не виконано: ${payload.error ?? ""}` },
            ]);
          }
          break;
        case "agent_say":
          setLines((l) => [...l, { who: "agent", text: payload.text }]);
          break;
        case "confirm_request":
          setPending(payload);
          break;
        case "stop":
          setRunning(false);
          setPending(null);
          if (payload.reason !== "done") {
            setLines((l) => [
              ...l,
              { who: "system", text: `Зупинено: ${STOP_REASONS[payload.reason] ?? payload.reason}` },
            ]);
          }
          break;
      }
    });
    return () => {
      off.then((f) => f());
    };
  }, []);

  async function send() {
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    setLines((l) => [...l, { who: "user", text }]);
    setRunning(true);
    if (!inTauri) return;
    try {
      await invoke("user_message", { text });
    } catch (e) {
      setRunning(false);
      setLines((l) => [...l, { who: "system", text: `Помилка: ${String(e)}` }]);
    }
  }

  async function answer(approved: boolean) {
    if (!pending) return;
    const actionId = pending.action.id;
    setPending(null);
    if (inTauri) await invoke("confirm_response", { actionId, approved });
  }

  async function talk(active: boolean) {
    if (active === talking) return;
    setTalking(active);
    if (inTauri) await invoke("listen", { active });
  }

  async function stop() {
    setRunning(false);
    setPending(null);
    if (inTauri) await invoke("stop", { reason: "user_button" });
  }

  return (
    <main className="panel">
      <header>
        <strong>Canopy</strong>
        <span className={running ? "dot on" : "dot"} aria-label={running ? "працює" : "очікує"} />
        {lastStep && <small className="timing">{lastStep}</small>}
        <button onClick={() => setShowModels((v) => !v)} aria-pressed={showModels}>
          Моделі
        </button>
        <button className="stop" onClick={stop} disabled={!running}>
          Стоп
        </button>
      </header>

      {perms && (perms.screen_recording === "denied" || perms.accessibility === "denied") && (
        <section className="confirm" role="alert">
          <p>
            Canopy потрібні дозволи «Запис екрана» та «Універсальний доступ» у Системних
            параметрах. Після «Запису екрана» macOS може попросити перезапустити застосунок.
          </p>
          <button onClick={() => void invoke("request_permissions")}>Відкрити налаштування</button>
        </section>
      )}

      {showModels && <Models onClose={() => setShowModels(false)} />}

      <section className="log" aria-live="polite" hidden={showModels}>
        {lines.map((l, i) => (
          <p key={i} className={l.who}>
            {l.text}
          </p>
        ))}
      </section>

      {pending && (
        <section className="confirm" role="alertdialog" aria-label="Підтвердження дії">
          <p>
            <strong>{pending.summary}</strong>
          </p>
          {pending.action.kind === "type" && pending.action.text && (
            <pre className="typed">{pending.action.text}</pre>
          )}
          {pending.action.target?.name && <p>Елемент: «{pending.action.target.name}»</p>}
          {pending.window && <p>Вікно: {pending.window}</p>}
          {pending.why && (
            <p className="why">
              Чому питаю:{" "}
              {pending.why.startsWith("judge: ")
                ? "модель-суддя: " + pending.why.slice(7)
                : (WHY[pending.why] ?? pending.why)}
            </p>
          )}
          <div>
            <button onClick={() => answer(true)}>Дозволити</button>
            <button onClick={() => answer(false)}>Скасувати</button>
          </div>
        </section>
      )}

      <form
        className="input"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Що зробити? Подвійний Esc зупиняє агента"
          aria-label="Завдання для Canopy"
        />
        <button type="submit">Надіслати</button>
        {voice && voice.state !== "off" && (
          <button
            type="button"
            className={talking ? "talk on" : "talk"}
            title="Утримуйте, щоб говорити (або Ctrl+Alt+Space)"
            onPointerDown={() => void talk(true)}
            onPointerUp={() => void talk(false)}
            onPointerLeave={() => void talk(false)}
          >
            {talking ? "Слухаю…" : "Говорити"}
          </button>
        )}
      </form>
    </main>
  );
}
