export function createMouthRenderer(context, motion) {
  if (!motion) return null;
  const { x, y, width, height, opening_top: openingTop, opening_bottom: openingBottom,
    lower_lip_bottom: lipBottom } = motion;
  const patchBottom = y + height;
  if (![x, y, width, height, openingTop, openingBottom, lipBottom].every(Number.isInteger)
    || x < 0 || y < 0 || width <= 0 || height <= 0
    || x + width > context.canvas.width || patchBottom > context.canvas.height
    || !(y < openingTop && openingTop < openingBottom && openingBottom < lipBottom && lipBottom < patchBottom)) return null;

  function patchContext() {
    const patch = document.createElement("canvas");
    patch.width = width;
    patch.height = height;
    return patch.getContext("2d");
  }

  const face = patchContext();
  const speakingMouth = patchContext();
  const mask = patchContext();
  if (!face || !speakingMouth || !mask) return null;

  mask.translate(width / 2, openingTop - y + (lipBottom - openingBottom) / 2);
  mask.scale(width * 0.42, height * 0.42);
  const feather = mask.createRadialGradient(0, 0, 0, 0, 0, 1);
  feather.addColorStop(0, "black");
  feather.addColorStop(0.74, "black");
  feather.addColorStop(1, "transparent");
  mask.fillStyle = feather;
  mask.fillRect(-1, -1, 2, 2);

  function drawStrip(image, sourceTop, sourceBottom, targetTop, targetBottom) {
    speakingMouth.drawImage(image, x, sourceTop, width, sourceBottom - sourceTop,
      0, targetTop - y, width, targetBottom - targetTop);
  }

  return {
    rememberFace() {
      face.clearRect(0, 0, width, height);
      face.drawImage(context.canvas, x, y, width, height, 0, 0, width, height);
    },
    draw(opening, closed, wide, fallback) {
      context.clearRect(x, y, width, height);
      context.drawImage(face.canvas, x, y);
      if (!opening || !closed || !wide) {
        if (fallback) context.drawImage(fallback, x, y, width, height, x, y, width, height);
        return;
      }

      // Move the lower lip while keeping the upper lip and outer face anchored.
      const gap = Math.max(1, Math.round((openingBottom - openingTop) * (0.06 + 0.52 * opening)));
      const targetOpeningBottom = openingTop + gap;
      const targetLipBottom = targetOpeningBottom + lipBottom - openingBottom;
      speakingMouth.clearRect(0, 0, width, height);
      drawStrip(wide, y, openingTop, y, openingTop);
      drawStrip(wide, openingTop, openingBottom, openingTop, targetOpeningBottom);
      drawStrip(wide, openingBottom, lipBottom, targetOpeningBottom, targetLipBottom);
      drawStrip(wide, lipBottom, patchBottom, targetLipBottom, patchBottom);
      speakingMouth.globalCompositeOperation = "destination-in";
      speakingMouth.drawImage(mask.canvas, 0, 0);
      speakingMouth.globalCompositeOperation = "source-over";

      context.drawImage(closed, x, y, width, height, x, y, width, height);
      context.save();
      context.globalAlpha = Math.min(1, opening / 0.20);
      context.drawImage(speakingMouth.canvas, x, y);
      context.restore();
    },
  };
}
