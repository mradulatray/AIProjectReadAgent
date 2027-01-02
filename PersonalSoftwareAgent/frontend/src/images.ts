export interface Screenshot { data: string; thumb: string } // base64 for the backend, and a small preview for the chat
export const MAX_SCREENSHOTS = 3;
const MAX_SIDE = 1568; // larger images are scaled down by Claude anyway

function draw(bitmap: ImageBitmap, side: number, quality: number): string {
  const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#fff"; // JPEG has no transparency
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", quality);
}

export async function readScreenshot(file: File): Promise<Screenshot> {
  const bitmap = await createImageBitmap(file);
  try {
    return { data: draw(bitmap, MAX_SIDE, 0.9).split(",")[1], thumb: draw(bitmap, 200, 0.7) };
  } finally {
    bitmap.close();
  }
}
