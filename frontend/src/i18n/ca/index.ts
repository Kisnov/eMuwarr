// Catalan texts, one file per area mirroring en/ (each exports one map), keyed by the Spanish text. Picked up automatically.
const AREAS = import.meta.glob<Record<string, Record<string, string>>>(['./*.ts', '!./index.ts'], { eager: true })

export const CA_PARTS: Record<string, Record<string, string>> = Object.fromEntries(
  Object.entries(AREAS).map(([path, module]) => [path.slice(2, -3), Object.values(module)[0]]),
)

export const CA: Record<string, string> = Object.assign({}, ...Object.values(CA_PARTS))
