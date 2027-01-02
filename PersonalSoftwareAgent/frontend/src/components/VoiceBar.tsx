import { useEffect, useState } from "react";
import { getVoices, type Language, type Voice } from "../api";
import { SPEEDS, chosenLanguage, chosenSpeed, chosenVoice, saveLanguage, saveSpeed, saveVoice, type VoiceState, type VoiceView } from "../voice";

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
  onLanguageChange: () => void;
}

export function VoiceBar({ view, busy, onListen, onContinue, onEnd, onVoiceChange, onLanguageChange }: Props) {
  const [, refresh] = useState(0);
  const language = chosenLanguage();
  const [voices, setVoices] = useState<Voice[]>([]);
  useEffect(() => {
    let current = true;
    getVoices(language)
      .then((list) => current && setVoices(list))
      .catch(() => current && setVoices([])); // without a list the default voice is used
    return () => {
      current = false;
    };
  }, [language]);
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
        <div className="voice-options">
          <select
            aria-label="Language"
            value={language}
            disabled={view.state === "thinking" || view.state === "speaking"}
            onChange={(e) => { saveLanguage(e.target.value as Language); refresh((n) => n + 1); onLanguageChange(); }}
          >
            <option value="en">English</option>
            <option value="hi">हिन्दी / Hinglish</option>
          </select>
          {voices.length > 0 && <>
            <select aria-label="Voice" value={voice.name} onChange={(e) => { saveVoice(e.target.value); changed(); }}>
              {voices.map((v) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
            </select>
            <select aria-label="Speaking speed" value={chosenSpeed()} onChange={(e) => { saveSpeed(Number(e.target.value)); changed(); }}>
              {SPEEDS.map((s) => <option key={s} value={s}>{s}× speed</option>)}
            </select>
          </>}
        </div>
      </div>
      {view.state === "speaking" && <button type="button" className="ghost" onClick={onListen}>Interrupt</button>}
      {view.state === "paused" && <button type="button" className="ghost" onClick={onContinue} disabled={busy}>Continue</button>}
      <button type="button" className="ghost" onClick={onEnd}>End voice</button>
    </div>
  );
}
