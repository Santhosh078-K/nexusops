export interface DeleteDialogCallbacks<T> {
  setDeleting: (value: boolean) => void;
  setError: (message: string | null) => void;
  setTarget: (target: T | null) => void;
}

export async function runConfirmedDelete<T>(
  target: T | null,
  isDeleting: boolean,
  deleteFn: (target: T) => Promise<unknown>,
  onDeleted: (target: T) => Promise<void> | void,
  callbacks: DeleteDialogCallbacks<T>,
  fallbackMessage: string
): Promise<boolean> {
  if (!target || isDeleting) {
    return false;
  }
  callbacks.setDeleting(true);
  callbacks.setError(null);
  try {
    await deleteFn(target);
  } catch (err: unknown) {
    const message =
      err instanceof Error && err.message ? err.message : fallbackMessage;
    callbacks.setError(message);
    callbacks.setDeleting(false);
    return false;
  }

  callbacks.setTarget(null);
  callbacks.setDeleting(false);
  await onDeleted(target);
  return true;
}
