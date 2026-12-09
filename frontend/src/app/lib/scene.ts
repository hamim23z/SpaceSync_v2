import * as THREE from "three";
import { DRACOLoader } from "three/addons/loaders/DRACOLoader.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
import { LayoutResult, StyleTag } from "./types";

export const STYLE_COLORS: Record<StyleTag, string> = {
  modern: "#3b82f6",
  cozy: "#d97706",
  minimal: "#64748b",
  classic: "#9f1239",
};

const DEFAULT_HEIGHT_CM = 80;

//IKEA 3D models (.glb)
export let DRACO_PATH = "https://www.gstatic.com/draco/versioned/decoders/1.5.6/";
export const setDracoPath = (path: string) => {
  DRACO_PATH = path;
};

let gltfLoader: GLTFLoader | null = null;
const modelCache = new Map<string, Promise<THREE.Object3D | null>>();

function loadModel(url: string): Promise<THREE.Object3D | null> {
  let p = modelCache.get(url);
  if (!p) {
    if (!gltfLoader) {
      const draco = new DRACOLoader();
      draco.setDecoderPath(DRACO_PATH);
      gltfLoader = new GLTFLoader();
      gltfLoader.setDRACOLoader(draco);
      gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    }
    p = gltfLoader.loadAsync(url).then((g) => g.scene as THREE.Object3D).catch(() => null);
    modelCache.set(url, p);
  }
  return p.then((m) => (m ? m.clone(true) : null));
}

function fitModel(model: THREE.Object3D, sizeX: number, sizeY: number, sizeZ: number): THREE.Object3D {
  const wrap = new THREE.Group();
  wrap.add(model);
  const box = new THREE.Box3();
  box.setFromObject(wrap);
  const raw = box.getSize(new THREE.Vector3());
  if ((raw.x - raw.z) * (sizeX - sizeZ) < 0) wrap.rotation.y = Math.PI / 2;
  wrap.updateMatrixWorld(true);
  box.setFromObject(wrap);
  const size = box.getSize(new THREE.Vector3());
  const ratio = size.y / sizeY;
  // Fix the height only if it's far off, then shrink (never stretch) so the model also fits
  // inside its footprint on the floor plan instead of poking into neighbours or walls.
  let s = ratio < 0.7 || ratio > 1.43 ? sizeY / size.y : 1;
  s = Math.min(s, (sizeX * 1.05) / size.x, (sizeZ * 1.05) / size.z);
  wrap.scale.setScalar(s);
  wrap.updateMatrixWorld(true);
  box.setFromObject(wrap);
  const c = box.getCenter(new THREE.Vector3());
  wrap.position.set(-c.x, -box.min.y, -c.z);
  wrap.traverse((o) => {
    if ((o as THREE.Mesh).isMesh) {
      o.castShadow = true;
      o.receiveShadow = true;
    }
  });
  return wrap;
}

//item photos
const photoCache = new Map<string, Promise<HTMLImageElement | null>>();

function loadPhoto(url: string): Promise<HTMLImageElement | null> {
  let p = photoCache.get(url);
  if (!p) {
    p = new Promise((resolve) => {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => resolve(img);
      img.onerror = () => resolve(null);
      img.src = url;
    });
    photoCache.set(url, p);
  }
  return p;
}

export function makeCutout(img: HTMLImageElement): { canvas: HTMLCanvasElement; aspect: number } | null {
  const k = Math.min(1, 512 / Math.max(img.width, img.height));
  const w = Math.max(8, Math.round(img.width * k));
  const h = Math.max(8, Math.round(img.height * k));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
  ctx.drawImage(img, 0, 0, w, h);
  let data: ImageData;
  try {
    data = ctx.getImageData(0, 0, w, h);
  } catch {
    return null;
  }
  const px = data.data;
  const isWhite = (i: number) => {
    const r = px[i * 4], g = px[i * 4 + 1], b = px[i * 4 + 2];
    return Math.min(r, g, b) >= 242 && Math.max(r, g, b) - Math.min(r, g, b) <= 12;
  };

  let border = 0, white = 0;
  for (let x = 0; x < w; x++) for (const y of [0, h - 1]) { border++; if (isWhite(y * w + x)) white++; }
  for (let y = 1; y < h - 1; y++) for (const x of [0, w - 1]) { border++; if (isWhite(y * w + x)) white++; }
  if (white / border < 0.8) return null;

  const bg = new Uint8Array(w * h);
  const stack: number[] = [];
  const push = (i: number) => { if (!bg[i] && isWhite(i)) { bg[i] = 1; stack.push(i); } };
  for (let x = 0; x < w; x++) { push(x); push((h - 1) * w + x); }
  for (let y = 0; y < h; y++) { push(y * w); push(y * w + w - 1); }
  while (stack.length) {
    const i = stack.pop()!;
    const x = i % w, y = (i / w) | 0;
    if (x > 0) push(i - 1);
    if (x < w - 1) push(i + 1);
    if (y > 0) push(i - w);
    if (y < h - 1) push(i + w);
  }

  const nearBg = (x: number, y: number) => {
    for (let dy = -2; dy <= 2; dy++) {
      const yy = y + dy;
      if (yy < 0 || yy >= h) continue;
      for (let dx = -2; dx <= 2; dx++) {
        const xx = x + dx;
        if (xx >= 0 && xx < w && bg[yy * w + xx]) return true;
      }
    }
    return false;
  };
  let minX = w, minY = h, maxX = -1, maxY = -1, kept = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (!bg[i] && nearBg(x, y)) {
        const r = px[i * 4], g = px[i * 4 + 1], b = px[i * 4 + 2];
        if ((r + g + b) / 3 > 185 && Math.max(r, g, b) - Math.min(r, g, b) < 40) bg[i] = 2;
      }
    }
  }
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (bg[i]) { px[i * 4 + 3] = 0; continue; }
      kept++;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
  }
  if (kept < 0.06 * w * h || kept > 0.9 * w * h || maxX < 0) return null;
  ctx.putImageData(data, 0, 0);

  const pad = 2;
  const cx = Math.max(0, minX - pad), cy = Math.max(0, minY - pad);
  const cw = Math.min(w, maxX + pad + 1) - cx, ch = Math.min(h, maxY + pad + 1) - cy;
  const out = document.createElement("canvas");
  out.width = cw;
  out.height = ch;
  out.getContext("2d")!.drawImage(canvas, cx, cy, cw, ch, 0, 0, cw, ch);
  return { canvas: out, aspect: cw / ch };
}

export const roomSizeM = (layout: LayoutResult) => ({
  width: (layout.room.cols * layout.room.cell_cm) / 100,
  depth: (layout.room.rows * layout.room.cell_cm) / 100,
});


export function buildFurniture(layout: LayoutResult, withEdges = true, faceCamera = true): THREE.Group {
  const group = new THREE.Group();
  group.name = "furniture";
  const waiting: Promise<unknown>[] = [];
  const cell = layout.room.cell_cm / 100;

  for (const p of layout.items) {
    const sizeX = p.h * cell;
    const sizeZ = p.w * cell;
    const sizeY = (p.height_cm ?? DEFAULT_HEIGHT_CM) / 100;
    const color = STYLE_COLORS[p.style];

    const item = new THREE.Group();
    item.name = p.name;
    item.position.set((p.y + p.h / 2) * cell, 0, (p.x + p.w / 2) * cell);

    const geo = new THREE.BoxGeometry(sizeX, sizeY, sizeZ);
    const box = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, roughness: 0.7, metalness: 0.05 }));
    box.position.y = sizeY / 2;
    box.castShadow = true;
    box.receiveShadow = true;
    if (withEdges) {
      box.add(
        new THREE.LineSegments(
          new THREE.EdgesGeometry(geo),
          new THREE.LineBasicMaterial({ color: "#0f172a", transparent: true, opacity: 0.35 })
        )
      );
    }
    item.add(box);
    group.add(item);

    const upgrade = async () => {
      if (p.model_url) {
        const model = await loadModel(p.model_url);
        if (model) {
          item.remove(box);
          geo.dispose();
          item.add(fitModel(model, sizeX, sizeY, sizeZ));
          return;
        }
      }
      if (p.image_url) {
        const img = await loadPhoto(p.image_url);
        const cut = img ? makeCutout(img) : null;
        if (!cut) return;
        item.remove(box);
        geo.dispose();

        const plate = new THREE.Mesh(
          new THREE.BoxGeometry(sizeX, 0.012, sizeZ),
          new THREE.MeshStandardMaterial({ color, transparent: true, opacity: 0.35, roughness: 1 })
        );
        plate.position.y = 0.006;
        item.add(plate);

        let ph = sizeY;
        let pw = ph * cut.aspect;
        // The photo card turns to face the camera, so keep it no wider than the footprint.
        const maxW = Math.max(sizeX, sizeZ);
        if (pw > maxW) {
          ph *= maxW / pw;
          pw = maxW;
        }
        const tex = new THREE.CanvasTexture(cut.canvas);
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.anisotropy = 4;
        const card = new THREE.Mesh(
          new THREE.PlaneGeometry(pw, ph),
          new THREE.MeshBasicMaterial({ map: tex, transparent: true, alphaTest: 0.02, side: THREE.DoubleSide, toneMapped: false })
        );
        card.position.y = ph / 2;
        card.name = `${p.name} (photo)`;
        card.userData.billboard = faceCamera;
        item.add(card);
      }
    };
    if (p.model_url || p.image_url) waiting.push(upgrade());
  }
  group.userData.ready = Promise.all(waiting);
  return group;
}

export function faceCutoutsToCamera(furniture: THREE.Object3D, camera: THREE.Camera) {
  furniture.children.forEach((item) => {
    item.children.forEach((c) => {
      if (c.userData.billboard) c.rotation.y = Math.atan2(camera.position.x - item.position.x, camera.position.z - item.position.z);
    });
  });
}

export function buildRoomShell(layout: LayoutResult): THREE.Group {
  const group = new THREE.Group();
  group.name = "room";
  const { width, depth } = roomSizeM(layout);
  const cell = layout.room.cell_cm / 100;

  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(width, depth),
    new THREE.MeshStandardMaterial({ color: "#e7e2d8", roughness: 1 })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(width / 2, 0, depth / 2);
  floor.receiveShadow = true;
  group.add(floor);

  const grid = new THREE.GridHelper(Math.max(width, depth), Math.round(Math.max(width, depth) / cell), "#b9b3a6", "#d3cec2");
  grid.position.set(width / 2, 0.002, depth / 2);
  group.add(grid);

  const wallMat = new THREE.MeshStandardMaterial({ color: "#f4f1ea", roughness: 1, transparent: true, opacity: 0.9 });
  const wallH = 0.6;
  const back = new THREE.Mesh(new THREE.BoxGeometry(width, wallH, 0.05), wallMat);
  back.position.set(width / 2, wallH / 2, -0.025);
  const left = new THREE.Mesh(new THREE.BoxGeometry(0.05, wallH, depth), wallMat);
  left.position.set(-0.025, wallH / 2, depth / 2);
  group.add(back, left);

  const doorCol = Math.floor(layout.room.cols / 2);
  const door = new THREE.Mesh(
    new THREE.BoxGeometry(cell * 1.6, 0.02, 0.06),
    new THREE.MeshStandardMaterial({ color: "#16a34a" })
  );
  door.name = "door";
  door.position.set((doorCol + 0.5) * cell, 0.011, depth + 0.03);
  group.add(door);

  return group;
}

export function buildArGroup(layout: LayoutResult): THREE.Group {
  const root = new THREE.Group();
  root.name = "spacesync-layout";
  const { width, depth } = roomSizeM(layout);

  const slab = new THREE.Mesh(
    new THREE.BoxGeometry(width, 0.01, depth),
    new THREE.MeshStandardMaterial({ color: "#0b6b63", transparent: true, opacity: 0.25 })
  );
  slab.position.set(width / 2, 0.005, depth / 2);
  root.add(slab, buildFurniture(layout, false, false));
  root.position.set(-width / 2, 0, -depth / 2);

  const wrapper = new THREE.Group();
  wrapper.add(root);
  wrapper.userData.ready = root.children.find((c) => c.name === "furniture")?.userData.ready ?? Promise.resolve();
  return wrapper;
}