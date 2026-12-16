/**
 * Readiness of the Map layout, kept apart from `./index.ts` so the registry can know it without
 * loading the module: `./index.ts` is reached only through a dynamic import (the Map home pulls in
 * the estate canvas, which must stay out of the entry chunk and out of jsdom). PRP-142 item 6
 * completed the layout, so it is true; `./index.ts` uses the same constant.
 */
export const MAP_LAYOUT_READY: boolean = true;
