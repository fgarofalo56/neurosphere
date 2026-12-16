/**
 * Readiness of the Map layout, kept apart from `./index.ts` so the registry can know it without
 * loading the module: `./index.ts` is reached only through a dynamic import (the Map home pulls in
 * the map renderer, which must stay out of the entry chunk and out of jsdom). Item 6 sets it to
 * true once the Map layout is complete; `./index.ts` uses the same constant.
 */
export const MAP_LAYOUT_READY: boolean = false;
