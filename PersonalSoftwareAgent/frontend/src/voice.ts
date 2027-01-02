// Hands-free conversation: listen, ask, read the reply aloud, listen again.
// Listening uses the browser's speech recognition. Replies are spoken by the backend with the voices of this Mac,
// because browsers do not offer the natural ones to web pages.
import { getSpeech, type Language } from "./api";
import { readStored, writeStored } from "./storage";

export type VoiceState = "off" | "preparing" | "listening" | "thinking" | "speaking" | "paused";
export interface VoiceView { state: VoiceState; text: string }
export const VOICE_OFF: VoiceView = { state: "off", text: "" };

// TypeScript has no complete types for this API yet.
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  processLocally?: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  onaudiostart: (() => void) | null;
  onspeechstart: (() => void) | null;
  start(): void;
  abort(): void;
}
interface RecognitionClass {
  new (): Recognition;
  available?(o: { langs: string[]; processLocally: boolean }): Promise<string>;
  install?(o: { langs: string[]; processLocally: boolean }): Promise<boolean>;
}
const recognitionClass = () => {
  const w = window as unknown as Record<string, RecognitionClass | undefined>;
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
};

const ONLINE_OK_KEY = "code-agent.voice-online.v1";
const SEND_AFTER_MS = 1800; // silence that ends a question
const MIC_OPEN_MS = 15_000; // includes the time to answer the browser's permission question
const NO_SOUND_MS = 7_000;
const NO_TEXT_MS = 12_000; // speech was detected, but no words came back
const MAX_SILENT_ROUNDS = 3; // then stop listening, so the microphone is not left on
const ERRORS: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it for this page in the browser settings, then continue.",
  "service-not-allowed": "Speech recognition is turned off in this browser or in the system settings.",
  "audio-capture": "No microphone was found.",
  network: "This browser cannot reach its speech service. The network or a VPN may block it. Try another browser, such as Safari or Chrome.",
  "language-not-supported": "Speech recognition does not support this browser's language.",
};

/** Turn a Markdown reply into text that sounds right when read aloud. */
export function speakable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?(```|$)/g, "\n")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^[ \t]*(#+|[-*>]|\d+\.)[ \t]+/gm, "")
    .replace(/[`*]/g, "")
    .replace(/\|/g, " ")
    .replace(/https?:\/\/\S+/g, "link")
    .replace(/_+/g, " ")
    .replace(/([a-z\d]{2})([A-Z])/g, "$1 $2") // LoginService -> Login Service, but not iOS
    .replace(/([A-Z])([A-Z][a-z]{2})/g, "$1 $2") // URLSession -> URL Session
    .replace(/[ \t]+/g, " ")
    .trim();
}

const voiceKey = (language: Language) => `code-agent.voice-name.v2${language === "en" ? "" : `.${language}`}`;
const LANGUAGE_KEY = "code-agent.voice-language.v1";
const SPEED_KEY = "code-agent.voice-speed.v1";
export const SPEEDS = [0.75, 0.9, 1, 1.15, 1.3];
const DEFAULT_SPEED = 1;
const MAX_PART = 1500; // the backend accepts 2000 characters at a time

const PHRASES: Record<Language, { checking: string; sample: string }> = {
  en: { checking: "Let me check the code.", sample: "This is how I will read the answers." },
  hi: { checking: "एक मिनट, कोड देखते हैं।", sample: "जवाब इस आवाज़ में सुनाई देंगे।" },
};

export const chosenLanguage = (): Language => (readStored<Language>(LANGUAGE_KEY, "en") === "hi" ? "hi" : "en");
export const saveLanguage = (language: Language) => writeStored(LANGUAGE_KEY, language);

/** Empty until one is chosen: the backend then uses the voice set in macOS. */
export const chosenVoice = (): string => readStored(voiceKey(chosenLanguage()), "");
export const chosenSpeed = (): number => {
  const saved = readStored(SPEED_KEY, DEFAULT_SPEED);
  return SPEEDS.includes(saved) ? saved : DEFAULT_SPEED;
};
export const saveVoice = (name: string) => writeStored(voiceKey(chosenLanguage()), name);
export const saveSpeed = (speed: number) => writeStored(SPEED_KEY, speed);

const sentences = (markdown: string): string[] =>
  speakable(markdown).replace(/([.!?।])\s+/g, "$1\n").split(/\n+/).filter((p) => /[\p{L}\p{N}]/u.test(p));

/** Hands out the sentences of a reply while it is still being written. */
class SpokenReply {
  private text = "";
  private given = 0;
  private finished = false;
  private wake: () => void = () => undefined;

  update(text: string, finished = false): void {
    if (text.length < this.text.length && !finished) this.given = 0; // it starts over
    this.text = text;
    this.finished = finished;
    this.wake();
  }

  /** The next sentence, or null after the last one. */
  async next(): Promise<string | null> {
    for (;;) {
      const all = sentences(this.text);
      // The last sentence may still grow.
      if (this.given < (this.finished ? all.length : all.length - 1)) return all[this.given++];
      if (this.finished) return null;
      await new Promise<void>((resolve) => (this.wake = resolve));
    }
  }
}

export class VoiceConversation {
  private turn = 0; // callbacks of an older turn are ignored
  private timer: ReturnType<typeof setTimeout> | undefined;
  private watchdog: ReturnType<typeof setTimeout> | undefined; // so a step that hangs is always explained
  private recognition: Recognition | null = null;
  private audio: AudioContext | null = null;
  private source: AudioBufferSourceNode | null = null; // the sentence being played
  private loading = new AbortController(); // sentences being prepared
  private local = false;
  private lang = "en-US";

  /**
   * `ask` reports the reply while it is written, and resolves to the whole reply, or to null when there is none
   * (stopped or failed; the chat shows why).
   */
  constructor(private ask: (question: string, onDraft: (text: string) => void) => Promise<string | null>, private show: (view: VoiceView) => void) {}

  async start(): Promise<void> {
    // Created during the click: browsers block sound that does not follow one.
    this.audio ??= new AudioContext();
    void this.audio.resume();
    const turn = this.reset();
    this.show({ state: "preparing", text: "" });
    const problem = await this.prepare();
    if (turn !== this.turn) return;
    if (problem) this.pause(problem);
    else this.listen();
  }

  stop(): void {
    this.reset();
    this.show(VOICE_OFF);
  }

  pause(text: string): void {
    this.reset();
    this.show({ state: "paused", text });
  }

  private reset(): number {
    clearTimeout(this.timer);
    clearTimeout(this.watchdog);
    if (this.recognition) {
      this.recognition.onresult = this.recognition.onerror = this.recognition.onend = null;
      this.recognition.onaudiostart = this.recognition.onspeechstart = null;
      this.recognition.abort();
      this.recognition = null;
    }
    this.loading.abort();
    this.loading = new AbortController();
    this.source?.stop();
    this.source = null;
    return ++this.turn;
  }

  /** Returns what is wrong, or null when ready to listen. */
  private async prepare(): Promise<string | null> {
    if (!window.isSecureContext) return "Browsers allow the microphone only on this Mac (http://localhost:5173), not over the network address.";
    if ("brave" in navigator) return "Brave does not support speech recognition. Open http://localhost:5173 in Chrome or Safari to use voice.";
    const Recognizer = recognitionClass();
    if (!Recognizer) return "This browser does not support voice. Use Chrome or Safari.";

    this.local = false;
    let downloading = false;
    // Hindi recognition also understands Hinglish, and writes it in Devanagari.
    const english = navigator.language?.startsWith("en") ? navigator.language : "en-US";
    const langs = chosenLanguage() === "hi" ? ["hi-IN"] : [...new Set([english, "en-US"])];
    for (const lang of Recognizer.available ? langs : []) {
      const options = { langs: [lang], processLocally: true };
      try {
        const status = await Promise.race([
          Recognizer.available!(options),
          new Promise<string>((resolve) => setTimeout(() => resolve("timeout"), 3000)),
        ]);
        if (status === "available") {
          this.local = true;
          this.lang = lang;
          return null;
        }
        if (status === "downloadable" || status === "downloading") {
          // Not awaited: Chrome's download can stall forever without an error. Once it is there, the next start uses it.
          if (!downloading) Recognizer.install?.(options).catch(() => undefined);
          downloading = true;
        }
      } catch {
        // Not usable for this language: try the next one.
      }
    }
    this.lang = langs[0];
    if (readStored(ONLINE_OK_KEY, false)) return null;
    const ok = window.confirm(
      "On-device speech recognition is not ready in this browser, so your voice may be sent to the browser maker's online speech service (Google for Chrome, Apple for Safari).\n\nUse voice anyway?",
    );
    if (!ok) {
      return downloading
        ? "The browser was asked to download its on-device speech model. Try Continue again in a few minutes."
        : "Voice is off because on-device speech recognition is not available.";
    }
    writeStored(ONLINE_OK_KEY, true);
    return null;
  }

  listen(): void {
    const turn = this.reset();
    const recognition = new (recognitionClass()!)();
    this.recognition = recognition;
    recognition.lang = this.lang;
    recognition.continuous = true;
    recognition.interimResults = true;
    if (this.local) recognition.processLocally = true;
    let heard = "";
    let silentRounds = 0;
    const watch = (ms: number, then: () => void) => {
      clearTimeout(this.watchdog);
      this.watchdog = setTimeout(then, ms);
    };
    const open = () => {
      this.show({ state: "preparing", text: "Opening the microphone. Choose Allow if the browser asks." });
      watch(MIC_OPEN_MS, () => this.pause("The microphone did not open. Allow it for this page, and for this browser in System Settings > Privacy & Security > Microphone."));
      recognition.start();
    };
    recognition.onaudiostart = () => {
      if (heard) return;
      this.show({ state: "listening", text: "" });
      watch(NO_SOUND_MS, () => this.show({ state: "listening", text: "I cannot hear you yet. Check the input device in System Settings > Sound > Input." }));
    };
    recognition.onspeechstart = () => {
      if (!heard) watch(NO_TEXT_MS, () => this.pause("I heard speech, but the browser's speech service returned no words. The network or a VPN may block it. Try again, or use Safari."));
    };
    recognition.onresult = (e) => {
      heard = Array.from(e.results, (r) => r[0].transcript).join(" ").replace(/\s+/g, " ").trim();
      if (!heard) return;
      clearTimeout(this.watchdog);
      this.show({ state: "listening", text: heard });
      clearTimeout(this.timer);
      this.timer = setTimeout(() => void this.submit(heard), SEND_AFTER_MS);
    };
    recognition.onerror = (e) => {
      if (e.error !== "no-speech") this.pause(ERRORS[e.error] ?? `Speech recognition stopped (${e.error}).`);
    };
    recognition.onend = () => {
      if (turn !== this.turn) return;
      if (heard) void this.submit(heard);
      else if (++silentRounds < MAX_SILENT_ROUNDS) open();
      else this.pause("I did not hear anything, so the microphone is off.");
    };
    open();
  }

  /** Plays a sample of the chosen voice, unless a reply is being read or prepared. */
  async preview(state: VoiceState): Promise<void> {
    if (state !== "listening" && state !== "paused") return;
    const turn = this.reset(); // also closes the microphone, so it does not hear the sample
    const { sample } = PHRASES[chosenLanguage()];
    if (state === "listening") this.show({ state: "speaking", text: sample });
    const spoken = await this.sayText(sample, turn);
    if (turn !== this.turn) return;
    if (!spoken) this.pause("This voice could not be played. Choose another one.");
    else if (state === "listening") this.listen();
  }

  private async submit(question: string): Promise<void> {
    const turn = this.reset();
    this.show({ state: "thinking", text: question });
    void this.sayText(PHRASES[chosenLanguage()].checking, turn);
    const spoken = new SpokenReply();
    let reply: string | null = null;
    void this.ask(question, (text) => spoken.update(text)).then((answer) => {
      reply = answer;
      spoken.update(answer ?? "", true);
    });
    const first = await spoken.next();
    if (turn !== this.turn) return;
    if (first !== null) {
      const speaking = this.reset(); // also ends the "let me check" sentence
      this.show({ state: "speaking", text: "" });
      let started = false;
      const said = await this.say(async () => (started ? spoken.next() : ((started = true), first)), speaking);
      if (speaking !== this.turn) return;
      if (!said) return this.pause("The reply could not be read aloud. It is in the chat.");
    }
    if (reply === null) return this.pause("No complete answer this time. See the chat for details.");
    if (first === null) return this.pause("There was nothing to read aloud. The reply is in the chat.");
    this.listen();
  }

  private sayText(text: string, turn: number): Promise<boolean> {
    const parts = sentences(text);
    return this.say(async () => parts.shift() ?? null, turn);
  }

  /** Resolves to true once everything was read, false if it could not be. */
  private async say(nextSentence: () => Promise<string | null>, turn: number): Promise<boolean> {
    // One sentence at a time, so the first is heard soon. The next one is prepared while the current one plays.
    const audio = this.audio;
    if (!audio) return false;
    const { signal } = this.loading;
    const load = async (): Promise<AudioBuffer | null> => {
      const part = await nextSentence();
      if (part === null || turn !== this.turn) return null;
      return audio.decodeAudioData(await getSpeech(part.slice(0, MAX_PART), chosenVoice(), chosenSpeed(), chosenLanguage(), signal));
    };
    try {
      let next = load();
      for (;;) {
        const buffer = await next;
        if (turn !== this.turn) return false;
        if (!buffer) return true;
        next = load();
        next.catch(() => undefined); // handled when it is awaited
        if (audio.state !== "running") await audio.resume(); // Safari pauses it while the microphone is open
        if (turn !== this.turn) return false;
        await new Promise<void>((resolve) => {
          const source = audio.createBufferSource();
          this.source = source;
          source.buffer = buffer;
          source.connect(audio.destination);
          source.onended = () => resolve(); // also after stop()
          source.start();
        });
        if (turn !== this.turn) return false;
      }
    } catch {
      return false;
    }
  }
}
