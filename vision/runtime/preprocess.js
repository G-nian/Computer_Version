/**
 * 人脸裁剪与预处理：必须与 `vision/training/common.py` 的 PREPROCESS 完全一致。
 *
 * 训练侧（郭子毅）的规格：
 *   resize 224×224、bilinear、RGB、/255、ImageNet mean/std、EXIF 旋转
 * 浏览器侧的差异只有一处：训练数据是"已裁好的脸"，而浏览器拿到的是整帧 + 关键点，
 * 所以要先用关键点外接框裁成正方形再缩放。**裁剪算法不影响张量数值口径**，
 * 但 `resize / mean / std / scale / channel_order / interpolation` 必须逐项对齐，
 * 否则同一个模型在两边的输出会系统性偏移。
 */

/** 与 vision/training/common.py 的 PREPROCESS 对齐的字段（crop 一项两边语义不同，单独说明）。 */
export const PREPROCESS = Object.freeze({
  input_type: "image",
  resize: [224, 224],
  interpolation: "bilinear",
  antialias: true,
  channel_order: "RGB",
  scale: 255.0,
  mean: [0.485, 0.456, 0.406],
  std: [0.229, 0.224, 0.225],
});

/** 参与"是否与训练一致"判定的字段；crop 不参与（见文件头说明）。 */
export const COMPARED_KEYS = ["input_type", "resize", "interpolation", "channel_order", "scale", "mean", "std"];

export function preprocessMatches(manifestPreprocess) {
  if (!manifestPreprocess || typeof manifestPreprocess !== "object") {
    return { ok: false, problems: ["manifest 缺少 preprocessing"] };
  }
  const problems = [];
  for (const key of COMPARED_KEYS) {
    const want = JSON.stringify(PREPROCESS[key]);
    const got = JSON.stringify(manifestPreprocess[key]);
    if (want !== got) problems.push(`preprocessing.${key} 不一致：训练/推理规范=${want}，manifest=${got}`);
  }
  return { ok: problems.length === 0, problems };
}

/**
 * 把归一化的人脸框扩成正方形并裁到 size×size。
 * @param {{x0:number,y0:number,x1:number,y1:number}} box 归一化坐标
 * @returns {{sx:number,sy:number,size:number}} 归一化的裁剪窗口（供 drawImage 使用）
 */
export function squareCropWindow(box, expand = 1.2) {
  if (!box) return null;
  const width = Math.max(1e-6, box.x1 - box.x0);
  const height = Math.max(1e-6, box.y1 - box.y0);
  const side = Math.max(width, height) * expand;
  const cx = (box.x0 + box.x1) / 2;
  const cy = (box.y0 + box.y1) / 2;
  // 贴边时整体平移，避免裁到画布外导致补黑边
  const half = side / 2;
  let x0 = cx - half;
  let y0 = cy - half;
  if (x0 < 0) x0 = 0;
  if (y0 < 0) y0 = 0;
  if (x0 + side > 1) x0 = 1 - side;
  if (y0 + side > 1) y0 = 1 - side;
  return { sx: Math.max(0, x0), sy: Math.max(0, y0), size: Math.min(1, side) };
}

function makeCanvas(size) {
  if (typeof OffscreenCanvas === "function") return new OffscreenCanvas(size, size);
  if (typeof document !== "undefined" && typeof document.createElement === "function") {
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    return canvas;
  }
  // 没有 canvas 的环境（Node / 老浏览器）：调用方按 null 处理
  return null;
}

/**
 * 裁脸 → 224×224 RGB ImageData。
 * @param {HTMLVideoElement|VideoFrame|ImageBitmap|OffscreenCanvas} source
 * @param {object} box faceBox() 的返回值
 * @returns {{data:Uint8ClampedArray,width:number,height:number}|null}
 */
export function cropFaceTo224(source, box, { size = PREPROCESS.resize[0], expand = 1.2, canvas = null } = {}) {
  const window = squareCropWindow(box, expand);
  if (!window || !source) return null;
  const width = source.videoWidth ?? source.displayWidth ?? source.width ?? 0;
  const height = source.videoHeight ?? source.displayHeight ?? source.height ?? 0;
  if (!width || !height) return null;

  const target = canvas ?? makeCanvas(size);
  if (!target) return null;
  const ctx = target.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.imageSmoothingEnabled = PREPROCESS.interpolation !== "nearest";
  ctx.imageSmoothingQuality = "high";
  ctx.clearRect(0, 0, size, size);
  ctx.drawImage(
    source,
    window.sx * width,
    window.sy * height,
    window.size * width,
    window.size * height,
    0,
    0,
    size,
    size
  );
  return ctx.getImageData(0, 0, size, size);
}

/**
 * ImageData(RGB) → NCHW Float32Array，按 ImageNet mean/std 归一化。
 * 与 torchvision 的 ToTensor + Normalize 数值等价。
 */
export function toNCHWTensor(imageData, { mean = PREPROCESS.mean, std = PREPROCESS.std, scale = PREPROCESS.scale } = {}) {
  if (!imageData || !imageData.data) return null;
  const { width, height, data } = imageData;
  const plane = width * height;
  const out = new Float32Array(plane * 3);
  for (let i = 0; i < plane; i += 1) {
    const r = data[i * 4] / scale;
    const g = data[i * 4 + 1] / scale;
    const b = data[i * 4 + 2] / scale;
    out[i] = (r - mean[0]) / std[0];
    out[plane + i] = (g - mean[1]) / std[1];
    out[plane * 2 + i] = (b - mean[2]) / std[2];
  }
  return out;
}