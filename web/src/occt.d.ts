declare module "occt-import-js" {
  const init: (options?: { locateFile?: (name: string) => string }) => Promise<{
    ReadStepFile: (content: Uint8Array, params: unknown) => {
      success: boolean;
      meshes: {
        attributes: { position: { array: number[] }; normal?: { array: number[] } };
        index: { array: number[] };
      }[];
    };
  }>;
  export default init;
}
declare module "occt-import-js/dist/occt-import-js.wasm?url" {
  const url: string;
  export default url;
}
