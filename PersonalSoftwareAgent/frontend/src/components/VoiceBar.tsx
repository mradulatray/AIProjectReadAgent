import { useEffect, useState } from "react";
import { getVoices, type Voice } from "../api";
import { SPEEDS, chosenSpeed, chosenVoice, saveSpeed, saveVoice, type VoiceState, type VoiceView } from "../voice";

const STATUS: Record<VoiceState, string> = {
  off: "",
  preparing: "Getting ready…",
  listening: "Listening…",
  thinking: "Reading the code…",
  speaking: "Speaking…",
  paused: "Paused",
};

interface Props {
  view: VoiceView;
  busy: boolean;
  onListen: () => void; // interrupts a spoken reply
  onContinue: () => void;
  onEnd: () => void;
  onVoiceChange: () => void; // plays a sample
}

export function VoiceBar({ view, busy, onListen, onContinue, onEnd, onVoiceChange }: Props) {
  const [, refresh] = useState(0);
  const [voices, setVoices] = useState<Voice[]>([]);
  useEffect(() => {
    getVoices().then(setVoices).catch(() => undefined); // without a list the default voice is used
  }, []);
  const voice = voices.find((v) => v.name === chosenVoice()) ?? voices[0];
  const changed = () => {
    refresh((n) => n + 1);
    onVoiceChange();
  };

  return (
    <div className={`voice-bar ${view.state}`}>
      <span className="voice-orb" aria-hidden />
      <div className="voice-text">
        <strong role="status">{STATUS[view.state]}</strong>
        <span>{view.text || (view.state === "listening" ? "Ask your question. It is sent when you pause." : "")}</span>
        {voices.length > 0 && (
          <div className="voice-options">
            <select aria-label="Voice" value={voice.name} onChange={(e) => { saveVoice(e.target.value); changed(); }}>
              {voices.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
            </select>
            <select aria-label="Speaking speed" value={chosenSpeed()} onChange={(e) => { saveSpeed(Number(e.target.value)); changed(); }}>
              {SPEEDS.map((s) => <option key={s} value={s}>{s}× speed</option>)}
            </select>
          </div>
        )}
      </div>
      {view.state === "speaking" && <button type="button" className="ghost" onClick={onListen}>Interrupt</button>}
      {view.state === "paused" && <button type="button" className="ghost" onClick={onContinue} disabled={busy}>Continue</button>}
      <button type="button" className="ghost" onClick={onEnd}>End voice</button>
    </div>
  );
}
