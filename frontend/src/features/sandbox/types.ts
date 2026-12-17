/** Mirrors the API's `SandboxSummary` body. */
export interface SandboxSummary {
  readonly environment: "sandbox";
  readonly synthetic: true;
  readonly customer_id: string;
  /** False when this deployment has no sandbox; `unavailable_reason` then says why. */
  readonly available?: boolean;
  readonly unavailable_reason?: string | null;
  /** Null only while `available` is false. */
  readonly database: string | null;
  readonly counts: Readonly<Record<string, number>>;
  readonly relations: number;
  readonly total: number;
}
