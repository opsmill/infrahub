interface ModifierKeys {
  shiftKey: boolean;
  altKey: boolean;
  metaKey: boolean;
  ctrlKey: boolean;
}

export const hasModifierKey = (event: ModifierKeys) =>
  event.shiftKey || event.altKey || event.metaKey || event.ctrlKey;
