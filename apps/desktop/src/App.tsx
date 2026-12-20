import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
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
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [running, setRunning] = useState(false);
  const [perms, setPerms] = useState<Permissions | null>(null);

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
        case "error":
          setLines((l) => [...l, { who: "system", text: `Помилка: ${payload.message}` }]);
          break;
        case "action_request":
          setLines((l) => [...l, { who: "system", text: describe(payload.action) }]);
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

      <section className="log" aria-live="polite">
        {lines.map((l, i) => (
          <p key={i} className={l.who}>
            {l.text}
          </p>
        ))}
      </section>

      {pending && (
        <section className="confirm" role="alertdialog" aria-label="Підтвердження дії">
          <p>{pending.summary}</p>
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
        />
        <button type="submit">Надіслати</button>
      </form>
    </main>
  );
}
