/** Eyot's executor boundary. Engine commands and native events stay behind it. */
export interface RuntimeInput {
  input_id: string;
  input_sequence: number;
  execution_id: string | null;
  root_turn_id?: string;
  turn_id?: string;
  owner_epoch: number;
  delivery_mode: "notify" | "soft_inject" | "wake";
  kind: string;
  payload: Record<string, unknown>;
  expires_at: string;
}

export interface RuntimeControl {
  action: string;
  owner_epoch: number;
  control_request_id?: string;
  execution_id?: string;
  expires_at?: string;
  [key: string]: unknown;
}

export interface ExecutorFact {
  kind: string;
  execution_id?: string;
  input_id?: string;
  control_request_id?: string;
  data?: Record<string, unknown>;
}

export interface ExecutorServices {
  fact(event: ExecutorFact): Promise<Record<string, unknown>>;
  output(kind: string, executionId: string, data: Record<string, unknown>): Promise<Record<string, unknown>>;
  tool(executionId: string, operationId: string, name: string, args: Record<string, unknown>): Promise<unknown>;
  context(): Promise<unknown>;
  hasLease(): boolean;
  reconcile(): Promise<void>;
}

export interface ExecutorAdapter {
  readonly support: readonly string[];
  readonly ready: boolean;
  initialize(services: ExecutorServices): Promise<void>;
  applyInput(input: RuntimeInput): Promise<void>;
  applyControl(control: RuntimeControl): Promise<void>;
  close(): Promise<void>;
}
