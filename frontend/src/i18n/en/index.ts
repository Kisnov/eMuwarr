// English texts, one file per area (each exports one map), keyed by the Spanish text. Picked up automatically.
const AREAS = import.meta.glob<Record<string, Record<string, string>>>(['./*.ts', '!./index.ts'], { eager: true })

export const EN_PARTS: Record<string, Record<string, string>> = Object.fromEntries(
  Object.entries(AREAS).map(([path, module]) => [path.slice(2, -3), Object.values(module)[0]]),
)

export const EN: Record<string, string> = Object.assign({}, ...Object.values(EN_PARTS))
