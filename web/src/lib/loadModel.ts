import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import { ThreeMFLoader } from "three/examples/jsm/loaders/3MFLoader.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

export const SUPPORTED = ["stl", "obj", "3mf", "glb", "gltf", "step", "stp"];

export class UnsupportedFileError extends Error {}
export class CorruptFileError extends Error {}

export interface LoadedModel {
  object: THREE.Object3D; // Y-up, ready to add to a scene
  dimensionsMm: [number, number, number]; // width (x), depth (y), height (z)
  triangles: number;
  ext: string;
}

export const modelMaterial = () =>
  new THREE.MeshStandardMaterial({ color: 0xb4b2ff, metalness: 0.1, roughness: 0.55, side: THREE.DoubleSide });

export function extOf(name: string): string {
  return name.includes(".") ? name.split(".").pop()!.toLowerCase() : "";
}

function countTriangles(root: THREE.Object3D): number {
  let n = 0;
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh) {
      const g = mesh.geometry;
      n += (g.index ? g.index.count : g.getAttribute("position").count) / 3;
    }
  });
  return Math.round(n);
}

function applyMaterial(root: THREE.Object3D, material: THREE.Material | null) {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh && material) mesh.material = material;
  });
}

let occtPromise: Promise<unknown> | null = null;
async function loadOcct() {
  if (!occtPromise) {
    occtPromise = (async () => {
      const [{ default: init }, { default: wasmUrl }] = await Promise.all([
        import("occt-import-js"),
        import("occt-import-js/dist/occt-import-js.wasm?url"),
      ]);
      return init({ locateFile: () => wasmUrl });
    })();
  }
  return occtPromise as Promise<Awaited<ReturnType<typeof import("occt-import-js").default>>>;
}

async function parseStep(buffer: ArrayBuffer): Promise<THREE.Group> {
  const occt = await loadOcct();
  const result = occt.ReadStepFile(new Uint8Array(buffer), null);
  if (!result.success || !result.meshes.length) throw new CorruptFileError("STEP file could not be read.");
  const group = new THREE.Group();
  for (const m of result.meshes) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(m.attributes.position.array, 3));
    if (m.attributes.normal) g.setAttribute("normal", new THREE.Float32BufferAttribute(m.attributes.normal.array, 3));
    else g.computeVertexNormals();
    g.setIndex(m.index.array);
    group.add(new THREE.Mesh(g, modelMaterial()));
  }
  return group;
}

/** Parse a model file. CAD formats are Z-up and are rotated into three.js's Y-up world. */
export async function parseModel(name: string, buffer: ArrayBuffer): Promise<LoadedModel> {
  const ext = extOf(name);
  if (!SUPPORTED.includes(ext)) throw new UnsupportedFileError(`.${ext || "?"} files are not supported.`);

  let raw: THREE.Object3D;
  let zUp = true;
  try {
    if (ext === "stl") {
      const g = new STLLoader().parse(buffer);
      if (!g.getAttribute("position")?.count) throw new CorruptFileError("No triangles found.");
      if (!g.getAttribute("normal")) g.computeVertexNormals();
      raw = new THREE.Mesh(g, modelMaterial());
    } else if (ext === "obj") {
      raw = new OBJLoader().parse(new TextDecoder().decode(buffer));
      applyMaterial(raw, modelMaterial());
      zUp = false;
    } else if (ext === "3mf") {
      raw = new ThreeMFLoader().parse(buffer);
      applyMaterial(raw, modelMaterial());
    } else if (ext === "glb" || ext === "gltf") {
      raw = (await new GLTFLoader().parseAsync(buffer, "")).scene;
      zUp = false;
    } else {
      raw = await parseStep(buffer);
    }
  } catch (e) {
    if (e instanceof CorruptFileError) throw e;
    throw new CorruptFileError(e instanceof Error ? e.message : "File could not be read.");
  }

  const triangles = countTriangles(raw);
  if (!triangles) throw new CorruptFileError("No triangles found.");

  raw.updateMatrixWorld(true);
  const size = new THREE.Box3().setFromObject(raw).getSize(new THREE.Vector3());
  const dimensionsMm: [number, number, number] = zUp ? [size.x, size.y, size.z] : [size.x, size.z, size.y];

  const object = new THREE.Group();
  object.add(raw);
  if (zUp) object.rotation.x = -Math.PI / 2;
  return { object, dimensionsMm, triangles, ext };
}

/** Rebuild an STL ArrayBuffer from a loaded model (for analysis of STEP files). */
export async function toStl(model: LoadedModel): Promise<ArrayBuffer> {
  const { STLExporter } = await import("three/examples/jsm/exporters/STLExporter.js");
  const copy = model.object.clone(true);
  copy.rotation.set(0, 0, 0); // export in the original Z-up coordinates
  const out = new STLExporter().parse(copy, { binary: true }) as unknown as DataView;
  return out.buffer.slice(out.byteOffset, out.byteOffset + out.byteLength) as ArrayBuffer;
}
