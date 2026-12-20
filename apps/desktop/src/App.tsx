import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { AgentEvent } from "./protocol";

type Line = { who: "user" | "agent" | "system"; text: string };
type Pending = Extract<AgentEvent, { type: "confirm_request" }>;

const inTauri = "__TAURI_INTERNALS__" in window;

export function App() {
  const [lines, setLines] = useState<Line[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [running, setRunning] = useState(false);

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
          setLines((l) => [...l, { who: "system", text: `Зупинено: ${payload.reason}` }]);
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
          placeholder="Напишіть або утримуйте гарячу клавішу, щоб говорити"
        />
        <button type="submit">Надіслати</button>
      </form>
    </main>
  );
}
