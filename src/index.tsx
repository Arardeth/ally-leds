import {
  DialogButton,
  Focusable,
  PanelSection,
  PanelSectionRow,
  SliderField,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { callable, definePlugin } from "@decky/api";
import { useEffect, useRef, useState } from "react";
import { FaLightbulb } from "react-icons/fa";

type Mode = "solid" | "breathe" | "rainbow" | "spiral";
type Settings = { enabled: boolean; mode: Mode; color: number; color_right: number; brightness: number; speed: number };
type Target = "both" | "left" | "right";

const getSettings = callable<[], Settings>("get_settings");
const setSettings = callable<
  [enabled: boolean, mode: Mode, color: number, color_right: number, brightness: number, speed: number],
  boolean
>("set_settings");

const MODES: { id: Mode; label: string }[] = [
  { id: "solid", label: "Solid" },
  { id: "breathe", label: "Breathe" },
  { id: "rainbow", label: "Rainbow" },
  { id: "spiral", label: "Spiral" },
];

const PRESETS: { name: string; color: number }[] = [
  { name: "Red", color: 0xff0000 },
  { name: "Orange", color: 0xff6000 },
  { name: "Yellow", color: 0xffd000 },
  { name: "Green", color: 0x00ff00 },
  { name: "Cyan", color: 0x00ffff },
  { name: "Blue", color: 0x0000ff },
  { name: "Purple", color: 0x8000ff },
  { name: "Pink", color: 0xff0080 },
  { name: "White", color: 0xffffff },
  { name: "Teal", color: 0x00ff80 },
];

// Steam's gamepad navigation puts the "gpfocus" class on the focused element.
const CSS = `
.ally-leds-swatch, .ally-leds-mode { transition: transform 80ms ease, box-shadow 80ms ease; }
.ally-leds-swatch.gpfocus, .ally-leds-swatch:focus-visible {
  transform: scale(1.18); z-index: 2;
  outline: 3px solid #ffffff !important; outline-offset: 2px;
  box-shadow: 0 0 14px rgba(255,255,255,0.9) !important;
}
.ally-leds-mode.gpfocus, .ally-leds-mode:focus-visible {
  outline: 3px solid #ffffff !important; outline-offset: 1px;
  box-shadow: 0 0 10px rgba(255,255,255,0.7) !important;
}
`;

const hex = (c: number) => "#" + c.toString(16).padStart(6, "0");



const TARGETS: { id: Target; label: string }[] = [
  { id: "both", label: "Both" },
  { id: "left", label: "Left" },
  { id: "right", label: "Right" },
];

const darkText = (c: number) => c === 0xffffff || c === 0xffd000 || c === 0x00ffff || c === 0x00ff80;

function Content() {
  const [s, setS] = useState<Settings | null>(null);
  const [target, setTarget] = useState<Target>("both");
  const inflight = useRef(false);
  const pending = useRef<Settings | null>(null);

  useEffect(() => {
    getSettings().then(setS);
  }, []);

  // Send immediately; while a call is running keep only the newest value, so
  // dragging a slider never queues up stale updates.
  const push = async (n: Settings) => {
    if (inflight.current) {
      pending.current = n;
      return;
    }
    inflight.current = true;
    try {
      await setSettings(n.enabled, n.mode, n.color, n.color_right, n.brightness, n.speed);
    } finally {
      inflight.current = false;
    }
    const p = pending.current;
    if (p) {
      pending.current = null;
      push(p);
    }
  };

  const update = (patch: Partial<Settings>) => {
    if (!s) return;
    const next = { ...s, ...patch };
    setS(next);
    push(next);
  };

  if (!s) {
    return (
      <PanelSection>
        <PanelSectionRow>Loading…</PanelSectionRow>
      </PanelSection>
    );
  }

  const solid = s.mode === "solid";
  const usesColor = solid || s.mode === "breathe";
  const animated = !solid;
  const hwEffect = s.mode === "rainbow" || s.mode === "spiral";
  const t: Target = solid ? target : "both";

  const pick = (c: number) => {
    if (t === "left") update({ color: c });
    else if (t === "right") update({ color_right: c });
    else update({ color: c, color_right: c });
  };
  const isSelected = (c: number) =>
    t === "left" ? s.color === c : t === "right" ? s.color_right === c : s.color === c && s.color_right === c;

  const buttonRow = <T extends string>(items: { id: T; label: string }[], active: T, onPick: (id: T) => void, cols: number) => (
    <Focusable
      style={{ display: "grid", gridTemplateColumns: `repeat(${cols}, 1fr)`, gap: "6px", padding: "4px 0" }}
      flow-children="horizontal"
    >
      {items.map((m) => (
        <DialogButton
          key={m.id}
          className="ally-leds-mode"
          onClick={() => onPick(m.id)}
          style={{
            minWidth: 0,
            padding: "6px 4px",
            fontWeight: active === m.id ? 700 : 400,
            background: active === m.id ? "#1a9fff" : undefined,
            color: active === m.id ? "#fff" : undefined,
          }}
        >
          {active === m.id ? "✓ " : ""}
          {m.label}
        </DialogButton>
      ))}
    </Focusable>
  );

  return (
    <>
      <style>{CSS}</style>
      <PanelSection title="Joystick rings">
        <PanelSectionRow>
          <ToggleField label="Lights on" checked={s.enabled} onChange={(v) => update({ enabled: v })} />
        </PanelSectionRow>
        {s.enabled && (
          <>
            <PanelSectionRow>{buttonRow(MODES, s.mode, (id) => update({ mode: id }), 2)}</PanelSectionRow>

            {solid && <PanelSectionRow>{buttonRow(TARGETS, target, setTarget, 3)}</PanelSectionRow>}

            {usesColor && (
              <PanelSectionRow>
                <Focusable
                  style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: "8px", padding: "6px 4px" }}
                  flow-children="horizontal"
                >
                  {PRESETS.map((p) => {
                    const selected = isSelected(p.color);
                    return (
                      <DialogButton
                        key={p.name}
                        className="ally-leds-swatch"
                        aria-label={p.name}
                        onClick={() => pick(p.color)}
                        style={{
                          minWidth: 0,
                          width: "100%",
                          height: "34px",
                          padding: 0,
                          background: hex(p.color),
                          border: selected ? "3px solid #000" : "3px solid transparent",
                          color: darkText(p.color) ? "#000" : "#fff",
                          fontSize: "18px",
                          fontWeight: 900,
                        }}
                      >
                        {selected ? "✓" : ""}
                      </DialogButton>
                    );
                  })}
                </Focusable>
              </PanelSectionRow>
            )}

            {animated && (
              <PanelSectionRow>
                <SliderField
                  label="Speed"
                  value={s.speed}
                  min={0}
                  max={2}
                  step={1}
                  notchCount={3}
                  notchLabels={[
                    { notchIndex: 0, label: "Slow" },
                    { notchIndex: 1, label: "Medium" },
                    { notchIndex: 2, label: "Fast" },
                  ]}
                  onChange={(v) => update({ speed: v })}
                />
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              <SliderField
                label="Brightness"
                value={Math.max(10, Math.round((s.brightness / 255) * 10) * 10)}
                min={10}
                max={100}
                step={10}
                showValue
                valueSuffix="%"
                description={hwEffect ? "Rainbow and Spiral have 3 brightness levels: low, medium, high." : undefined}
                onChange={(v) => update({ brightness: Math.round((v / 100) * 255) })}
              />
            </PanelSectionRow>
          </>
        )}
      </PanelSection>
    </>
  );
}

export default definePlugin(() => ({
  name: "Ally LEDs",
  titleView: <div className={staticClasses.Title}>Ally LEDs</div>,
  content: <Content />,
  icon: <FaLightbulb />,
  onDismount() {},
}));
