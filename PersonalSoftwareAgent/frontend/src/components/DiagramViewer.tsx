import { PointerEvent, useEffect, useLayoutEffect, useRef, useState } from "react";

const MIN_ZOOM = 0.1;
const MAX_ZOOM = 4;
const STEP = 1.25;
const clamp = (zoom: number) => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));

/** The diagram on the full screen: scroll or drag to move, buttons, keys, pinch or Cmd/Ctrl + wheel to zoom. */
export function DiagramViewer({ src, alt, onClose }: { src: string; alt: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const image = useRef<HTMLImageElement>(null);
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  const current = useRef(1); // the latest zoom, for events that come faster than React draws
  // The point of the diagram (0 to 1) that must stay at a place on the screen while zooming.
  const anchor = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    area.current!.focus();
    return () => element.close();
  }, []);

  function zoomTo(next: number, clientX?: number, clientY?: number) {
    const box = area.current!.getBoundingClientRect();
    const picture = image.current!.getBoundingClientRect();
    const left = clientX ?? box.left + box.width / 2;
    const top = clientY ?? box.top + box.height / 2;
    anchor.current = { x: (left - picture.left) / picture.width, y: (top - picture.top) / picture.height, left, top };
    current.current = clamp(next);
    setZoom(current.current);
  }

  useLayoutEffect(() => {
    const a = anchor.current;
    if (!a) return;
    anchor.current = null;
    const picture = image.current!.getBoundingClientRect();
    area.current!.scrollLeft += picture.left + a.x * picture.width - a.left;
    area.current!.scrollTop += picture.top + a.y * picture.height - a.top;
  }, [zoom]);

  function fit(width: number, height: number) {
    const box = area.current!;
    return { all: clamp(Math.min(1, (box.clientWidth - 48) / width, (box.clientHeight - 48) / height)), height: (box.clientHeight - 48) / height };
  }

  function onLoad() {
    const { naturalWidth: width, naturalHeight: height } = image.current!;
    setSize({ width, height });
    // Fills the height but stays readable, so the platforms are compared by scrolling sideways.
    current.current = Math.min(1, Math.max(0.6, fit(width, height).height));
    setZoom(current.current);
  }

  // Not React handlers: those cannot stop the browser from zooming the whole page.
  useEffect(() => {
    const box = area.current!;
    const onWheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return; // a plain wheel scrolls; a trackpad pinch arrives with ctrlKey
      e.preventDefault();
      zoomTo(current.current * Math.exp(-Math.max(-50, Math.min(50, e.deltaY)) * 0.01), e.clientX, e.clientY);
    };
    // Safari reports a pinch with its own events.
    type Gesture = Event & { scale: number; clientX: number; clientY: number };
    let start = 1;
    const onGestureStart = (e: Event) => {
      e.preventDefault();
      start = current.current;
    };
    const onGesture = (e: Event) => {
      e.preventDefault();
      const g = e as Gesture;
      zoomTo(start * g.scale, g.clientX, g.clientY);
    };
    box.addEventListener("wheel", onWheel, { passive: false });
    box.addEventListener("gesturestart", onGestureStart);
    box.addEventListener("gesturechange", onGesture);
    return () => {
      box.removeEventListener("wheel", onWheel);
      box.removeEventListener("gesturestart", onGestureStart);
      box.removeEventListener("gesturechange", onGesture);
    };
  }, []);

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (e.pointerType !== "mouse" || e.button !== 0 || !image.current!.contains(e.target as Node)) return; // touch scrolls by itself
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, left: e.currentTarget.scrollLeft, top: e.currentTarget.scrollTop };
  }
  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    const d = drag.current;
    if (!d) return;
    e.currentTarget.scrollLeft = d.left - (e.clientX - d.x);
    e.currentTarget.scrollTop = d.top - (e.clientY - d.y);
  }
  const endDrag = () => {
    drag.current = null;
  };

  return (
    <dialog
      ref={dialog}
      className="viewer"
      aria-label="Flow diagram, full screen"
      onClose={onClose}
      onKeyDown={(e) => {
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        if (e.key === "+" || e.key === "=") zoomTo(current.current * STEP);
        else if (e.key === "-") zoomTo(current.current / STEP);
      }}
    >
      <div className="viewer-bar">
        <button type="button" className="ghost" aria-label="Zoom out" disabled={zoom <= MIN_ZOOM} onClick={() => zoomTo(current.current / STEP)}>−</button>
        <span className="viewer-zoom" role="status">{Math.round(zoom * 100)}%</span>
        <button type="button" className="ghost" aria-label="Zoom in" disabled={zoom >= MAX_ZOOM} onClick={() => zoomTo(current.current * STEP)}>+</button>
        <button type="button" className="ghost" disabled={!size} onClick={() => size && zoomTo(fit(size.width, size.height).all)}>Fit all</button>
        <button type="button" className="ghost" onClick={() => zoomTo(1)}>100%</button>
        <button type="button" className="ghost viewer-close" onClick={() => dialog.current!.close()}>Close</button>
      </div>
      {/* Focusable, so the arrow keys scroll. */}
      <div
        ref={area}
        className="viewer-area"
        tabIndex={0}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
      >
        <img ref={image} src={src} alt={alt} draggable={false} onLoad={onLoad} style={size ? { width: size.width * zoom, height: size.height * zoom } : undefined} />
      </div>
    </dialog>
  );
}
