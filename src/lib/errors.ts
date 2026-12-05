/**
 * Structured application errors.
 *
 * Phase 7.1 introduces a small, dependency-free error taxonomy so callers can
 * distinguish validation, permission, persistence, workspace, and restore
 * failures. Messages stay human-readable; codes are stable for tests and for a
 * future `/api/v1` transport. No secrets are ever placed in these errors.
 */

export type ErrorCode =
  | "VALIDATION_ERROR"
  | "PERMISSION_DENIED"
  | "NOT_FOUND"
  | "CONFLICT"
  | "PERSISTENCE_ERROR"
  | "STORAGE_QUOTA_EXCEEDED"
  | "STORAGE_UNAVAILABLE"
  | "SERIALIZATION_ERROR"
  | "DATABASE_VALIDATION_ERROR"
  | "MIGRATION_ERROR"
  | "RESTORE_VALIDATION_ERROR"
  | "WORKSPACE_SCOPE_ERROR"
  | "INTEGRATION_ERROR"
  | "UNKNOWN_ERROR";

export interface AppErrorOptions {
  cause?: unknown;
  details?: Record<string, unknown>;
}

export class AppError extends Error {
  readonly code: ErrorCode;
  readonly details?: Record<string, unknown>;

  constructor(code: ErrorCode, message: string, options: AppErrorOptions = {}) {
    super(message);
    this.name = new.target.name;
    this.code = code;
    this.details = options.details;
    if (options.cause !== undefined) {
      (this as { cause?: unknown }).cause = options.cause;
    }
  }

  toJSON(): {
    name: string;
    code: ErrorCode;
    message: string;
    details?: Record<string, unknown>;
  } {
    return {
      name: this.name,
      code: this.code,
      message: this.message,
      details: this.details,
    };
  }
}

export class ValidationError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("VALIDATION_ERROR", message, { details });
  }
}

export class PermissionError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("PERMISSION_DENIED", message, { details });
  }
}

export class NotFoundError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("NOT_FOUND", message, { details });
  }
}

export class ConflictError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("CONFLICT", message, { details });
  }
}

export class PersistenceError extends AppError {
  constructor(message: string, options: AppErrorOptions = {}) {
    super("PERSISTENCE_ERROR", message, options);
  }
}

export class StorageQuotaError extends AppError {
  constructor(message = "Browser storage is full. Your latest change was not saved.", options: AppErrorOptions = {}) {
    super("STORAGE_QUOTA_EXCEEDED", message, options);
  }
}

export class StorageUnavailableError extends AppError {
  constructor(message = "Browser storage is unavailable. Changes cannot be saved.", options: AppErrorOptions = {}) {
    super("STORAGE_UNAVAILABLE", message, options);
  }
}

export class SerializationError extends AppError {
  constructor(message = "The workspace could not be serialized for storage.", options: AppErrorOptions = {}) {
    super("SERIALIZATION_ERROR", message, options);
  }
}

export class DatabaseValidationError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("DATABASE_VALIDATION_ERROR", message, { details });
  }
}

export class MigrationError extends AppError {
  constructor(message: string, options: AppErrorOptions = {}) {
    super("MIGRATION_ERROR", message, options);
  }
}

export class WorkspaceScopeError extends AppError {
  constructor(message = "This record belongs to a different workspace.", details?: Record<string, unknown>) {
    super("WORKSPACE_SCOPE_ERROR", message, { details });
  }
}

export class RestoreValidationError extends AppError {
  readonly issues: string[];

  constructor(message: string, issues: string[] = [], details?: Record<string, unknown>) {
    super("RESTORE_VALIDATION_ERROR", message, { details: { ...details, issues } });
    this.issues = issues;
  }
}

export class IntegrationError extends AppError {
  constructor(message: string, details?: Record<string, unknown>) {
    super("INTEGRATION_ERROR", message, { details });
  }
}

export function isAppError(error: unknown): error is AppError {
  return error instanceof AppError;
}

export function toAppError(
  error: unknown,
  fallbackCode: ErrorCode = "UNKNOWN_ERROR",
): AppError {
  if (error instanceof AppError) return error;
  const message =
    error instanceof Error && error.message
      ? error.message
      : "An unexpected error occurred.";
  return new AppError(fallbackCode, message, { cause: error });
}

/** Safe, human-readable message for toasts and logs. Never includes secrets. */
export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  if (typeof error === "string" && error) return error;
  return "An unexpected error occurred.";
}

/** Stable code for programmatic handling, with a safe fallback. */
export function errorCode(error: unknown): ErrorCode {
  return error instanceof AppError ? error.code : "UNKNOWN_ERROR";
}
