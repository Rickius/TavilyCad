import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { fmtLength, type Units } from "../lib/format";

export interface ViewerHandle {
  resetView: () => void;
}

interface Props {
  object: THREE.Object3D | null;
  wireframe: boolean;
  grid: boolean;
  bounds?: boolean;
  units?: Units;
}

interface DimLabel { el: HTMLDivElement; pos: THREE.Vector3 }

interface Ctx {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  root: THREE.Group;
  gridHelper: THREE.GridHelper | null;
  boundsGroup: THREE.Group | null;
  labels: DimLabel[];
  render: () => void;
}

export const ViewerCanvas = forwardRef<ViewerHandle, Props>(function ViewerCanvas({ object, wireframe, grid, bounds = false, units = "mm" }, ref) {
  const host = useRef<HTMLDivElement>(null);
  const ctx = useRef<Ctx | null>(null);
  const gridOn = useRef(grid);
  gridOn.current = grid;

  function fit() {
    const c = ctx.current;
    if (!c) return;
    const box = new THREE.Box3().setFromObject(c.root);
    if (box.isEmpty()) return;
    const center = box.getCenter(new THREE.Vector3());
    const radius = box.getBoundingSphere(new THREE.Sphere()).radius || 1;
    const dist = radius / Math.sin(THREE.MathUtils.degToRad(c.camera.fov / 2)) * 1.1;
    c.camera.position.copy(center).add(new THREE.Vector3(1, 0.8, 1.2).normalize().multiplyScalar(dist));
    c.camera.near = dist / 100;
    c.camera.far = dist * 100;
    c.camera.updateProjectionMatrix();
    c.controls.target.copy(center);
    c.controls.update();
    c.render();
  }

  useImperativeHandle(ref, () => ({ resetView: fit }));

  useEffect(() => {
    const el = host.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 1000);
    scene.add(camera);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x3a3a4a, 1.1));
    const headlight = new THREE.DirectionalLight(0xffffff, 1.6);
    headlight.position.set(0.4, 0.8, 1);
    camera.add(headlight);
    const root = new THREE.Group();
    scene.add(root);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = false;

    const anchor = new THREE.Vector3();
    const render = () => {
      renderer.render(scene, camera);
      const labels = ctx.current?.labels ?? [];
      const w = el.clientWidth, h = el.clientHeight;
      for (const l of labels) {
        anchor.copy(l.pos).project(camera);
        const visible = anchor.z > -1 && anchor.z < 1;
        l.el.style.display = visible ? "block" : "none";
        const halfW = l.el.offsetWidth / 2 + 6, halfH = l.el.offsetHeight / 2 + 6;
        const x = Math.min(Math.max((anchor.x * 0.5 + 0.5) * w, halfW), Math.max(w - halfW, halfW));
        const y = Math.min(Math.max((-anchor.y * 0.5 + 0.5) * h, halfH), Math.max(h - halfH, halfH));
        l.el.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`;
      }
    };
    controls.addEventListener("change", render);

    const resize = () => {
      const { clientWidth: w, clientHeight: h } = el;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      render();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);

    ctx.current = { renderer, scene, camera, controls, root, gridHelper: null, boundsGroup: null, labels: [], render };
    resize();

    return () => {
      ro.disconnect();
      controls.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      ctx.current = null;
    };
  }, []);

  useEffect(() => {
    const c = ctx.current;
    if (!c) return;
    c.root.clear();
    if (c.gridHelper) {
      c.scene.remove(c.gridHelper);
      c.gridHelper.geometry.dispose();
      c.gridHelper = null;
    }
    if (object) {
      c.root.add(object);
      const box = new THREE.Box3().setFromObject(c.root);
      const size = box.getSize(new THREE.Vector3());
      const span = Math.max(size.x, size.z, size.y) * 2.2 || 10;
      const g = new THREE.GridHelper(span, 20, 0x5a5959, 0x2e2d2d);
      g.position.set((box.min.x + box.max.x) / 2, box.min.y, (box.min.z + box.max.z) / 2);
      g.visible = gridOn.current;
      c.scene.add(g);
      c.gridHelper = g;
    }
    fit();
  }, [object]);

  useEffect(() => {
    const c = ctx.current;
    const el = host.current;
    if (!c || !el) return;
    if (c.boundsGroup) {
      c.scene.remove(c.boundsGroup);
      c.boundsGroup.traverse((o) => { (o as THREE.LineSegments).geometry?.dispose(); });
      c.boundsGroup = null;
    }
    c.labels.forEach((l) => l.el.remove());
    c.labels = [];
    if (bounds && object) {
      const box = new THREE.Box3().setFromObject(c.root);
      const size = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      const group = new THREE.Group();
      const lines = new THREE.LineSegments(
        new THREE.EdgesGeometry(new THREE.BoxGeometry(size.x, size.y, size.z)),
        new THREE.LineBasicMaterial({ color: 0x79deeb, depthTest: false, transparent: true }),
      );
      lines.position.copy(center);
      lines.renderOrder = 999;
      group.add(lines);
      c.scene.add(group);
      c.boundsGroup = group;
      const pad = Math.max(size.x, size.y, size.z) * 0.05;
      const make = (text: string, pos: THREE.Vector3) => {
        const div = document.createElement("div");
        div.className = "dim-label";
        div.setAttribute("aria-hidden", "true");
        div.textContent = text;
        el.appendChild(div);
        c.labels.push({ el: div, pos });
      };
      // Scene is Y-up: x is width, z is depth, y is height.
      make(`W ${fmtLength(size.x, units)}`, new THREE.Vector3(center.x, box.min.y, box.max.z + pad));
      make(`D ${fmtLength(size.z, units)}`, new THREE.Vector3(box.max.x + pad, box.min.y, center.z));
      make(`H ${fmtLength(size.y, units)}`, new THREE.Vector3(box.max.x + pad, center.y, box.max.z + pad));
    }
    c.render();
  }, [object, bounds, units]);

  useEffect(() => {
    const c = ctx.current;
    if (!c) return;
    c.root.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh) return;
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      mats.forEach((m) => ((m as THREE.MeshStandardMaterial).wireframe = wireframe));
    });
    c.render();
  }, [wireframe, object]);

  useEffect(() => {
    const c = ctx.current;
    if (c?.gridHelper) {
      c.gridHelper.visible = grid;
      c.render();
    }
  }, [grid]);

  return <div ref={host} style={{ position: "absolute", inset: 0 }} aria-label="3D model viewer" role="img" />;
});
